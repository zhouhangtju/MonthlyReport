"""按数据源规划查询区间，先合并明细，再调用原有终端回收算法。"""
import calendar
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from openpyxl.utils.datetime import from_excel

from storage.database import connect, initialize
from storage.terminal_recovery import SOURCE_FILES, decode_cell

LINE = "integration_removal_order"
SERVICE = "eoms_service_removal_order"
INBOUND = "integration_terminal_inbound"
BASE = "integration_material_baseline"
NAMES = "terminal_material_names"
DATES = {LINE: "工单结束时间", SERVICE: "报结时间", INBOUND: "确认时间"}
DAY = timedelta(days=1)


def bounds(start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first.isoformat() != start or last.isoformat() != end or first > last:
        raise ValueError("起止日期格式为 YYYY-MM-DD，开始日期不能晚于结束日期")
    return first, last


def inventory(database, first, last):
    with connect(database) as conn:
        rows = conn.execute("""
            SELECT s.snapshot_id, s.dataset_code, s.row_count,
                   COALESCE(q.query_start,s.period_start) AS lo,
                   COALESCE(q.query_end,s.period_end) AS hi
            FROM tr_source_snapshot s JOIN etl_run e ON e.run_id=s.etl_run_id
            LEFT JOIN tr_source_query_range q ON q.snapshot_id=s.snapshot_id
            WHERE e.status='success' AND e.rows_failed=0 AND s.row_count>0
              AND e.dataset_code=s.dataset_code
              AND (s.dataset_code IN (?,?) OR
                   (COALESCE(q.query_start,s.period_start)<=? AND COALESCE(q.query_end,s.period_end)>=?))
            ORDER BY s.created_at DESC,s.snapshot_id DESC
        """, (BASE, NAMES, last.isoformat(), first.isoformat())).fetchall()
    # 参考表优先使用截止日之前最近的版本；如仅有后续版本，使用已知最新版本。
    available = [dict(row) for row in rows if row["dataset_code"] in SOURCE_FILES]
    return sorted(available, key=lambda r: (
        r["hi"] if r["dataset_code"] in (BASE, NAMES) and r["hi"] <= last.isoformat() else ""
    ), reverse=True)


def plan(first, last, snapshots):
    # 每个来源的每一天只选一个最新成功快照，不能按业务行数推断覆盖。
    owners = {code: {} for code in DATES}
    refs = {}
    for row in snapshots:
        code, sid = row["dataset_code"], row["snapshot_id"]
        if code not in DATES:
            refs.setdefault(code, sid)
            continue
        lo, hi = bounds(row["lo"], row["hi"])
        left, right = max(first, lo), min(last, hi)
        for offset in range((right - left).days + 1):
            owners[code].setdefault(left + offset * DAY, sid)
    missing = []
    for code, days in owners.items():
        cursor = first
        while cursor <= last:
            if cursor in days:
                cursor += DAY
                continue
            start = cursor
            limit = min(last, start.replace(day=calendar.monthrange(start.year, start.month)[1]))
            while cursor <= limit and cursor not in days:
                cursor += DAY
            missing.append((code, start.isoformat(), (cursor - DAY).isoformat()))
    for code in (BASE, NAMES):
        if code not in refs:
            missing.append((code, max(first, last.replace(day=1)).isoformat(), last.isoformat()))
    return owners, refs, missing


def fetch(database, code, start, end):
    """只下载缺失来源，入库补取不触发出库下载。"""
    if code == LINE:
        from collector.integration import zhuanxian_chaiji_export as line
        return line.collect(start, end, mode="database", database=database, refresh=True)
    if code == SERVICE:
        from collector.eoms import eoms_export_qiwan_auto_login as service
        return service.collect(start, end, mode="database", database=database, refresh=True,
                               historical=start < service.FIXED_BEGIN_CREATE_TIME[:10])

    from collector.integration import integration_dismantle as api
    with TemporaryDirectory(prefix="recovery_source_") as tmp:
        target = Path(tmp)
        if code == NAMES:
            path = Path(__file__).with_name(SOURCE_FILES[code])
        else:
            import requests
            with requests.Session() as session:
                session.verify = False
                session.headers.update({"User-Agent": "Mozilla/5.0", "Origin": api.CAS})
                session = api.login(session, api.DEFAULT_ACCOUNT, api.DEFAULT_PASSWORD)
                token = api.extract_token(session)
                if code == INBOUND:
                    ok = api.export_inbound(session, token, start[:7], start, end, target)
                else:
                    ok = api.export_material_baseline(session, token, target)
                if not ok:
                    raise RuntimeError(f"{code} 补取失败：{start} 至 {end}")
            path = target / SOURCE_FILES[code].format(month=start[:7])
        return api.finish_exports({code: path}, start, end, "database", database, inbound_end=end)


def business_day(value, epoch):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        value = from_excel(value, epoch)
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip().replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
    return datetime.strptime(text.split("T")[0].split(" ")[0], "%Y-%m-%d").date()


def content(conn, sid):
    row = conn.execute("SELECT workbook,sha256,row_count FROM tr_source_snapshot WHERE snapshot_id=?",
                       (sid,)).fetchone()
    if not row or hashlib.sha256(row["workbook"]).hexdigest() != row["sha256"]:
        raise ValueError(f"快照缺失或校验失败：{sid}")
    return row["workbook"], row["row_count"]


def snapshot_rows(conn, sid, expected):
    """以数据库行记录为准，缺行时禁止回退到原始工作簿。"""
    records = conn.execute(
        """SELECT source_row_number, cells_json FROM tr_source_row
           WHERE snapshot_id=? ORDER BY source_row_number""", (sid,)
    )
    count = 0
    for count, record in enumerate(records, 1):
        if record["source_row_number"] != count:
            raise ValueError(f"快照 {sid} 行号不连续，预期第 {count} 行")
        yield [decode_cell(value) for value in json.loads(record["cells_json"])]
    if not count or count != expected:
        raise ValueError(f"快照 {sid} 行数不一致：预期 {expected}，实际 {count}")


def restore_reference(conn, sid, target):
    """与月报一致，参考表沿用模板格式并覆盖数据库中的单元格值。"""
    from openpyxl.cell.cell import MergedCell

    blob, expected = content(conn, sid)
    book = load_workbook(BytesIO(blob), data_only=False)
    try:
        sheet = book.active
        for number, values in enumerate(snapshot_rows(conn, sid, expected), 1):
            for col, value in enumerate(values, 1):
                cell = sheet.cell(number, col)
                if not isinstance(cell, MergedCell):
                    cell.value = value
        book.save(target)
    finally:
        book.close()


def merge(conn, code, days, target):
    # 按选中区间的先后拼接，保留每段内原文件顺序及真实重复行。
    segments = defaultdict(list)
    previous = None
    for day, sid in sorted(days.items()):
        if sid != previous:
            segments[sid].append([day, day])
            previous = sid
        segments[sid][-1][1] = day
    output = Workbook(write_only=True)
    sheet = output.create_sheet()
    header = None
    count = 0
    try:
        for start, sid, end in sorted((a, sid, b) for sid, spans in segments.items() for a, b in spans):
            blob, expected = content(conn, sid)
            book = load_workbook(BytesIO(blob), read_only=True, data_only=False)
            try:
                # 工作簿只提供 Excel 日期基准，表头、时间和数量均取自同一组行记录。
                rows = snapshot_rows(conn, sid, expected)
                columns = [str(v or "").strip() for v in next(rows, ())]
                while columns and not columns[-1]:
                    columns.pop()
                if columns.count(DATES[code]) != 1:
                    raise ValueError(f"{code} 快照 {sid} 缺少唯一时间列 {DATES[code]}")
                if header is None:
                    header = columns
                    sheet.append(header)
                if header != columns:
                    raise ValueError(f"{code} 跨期表头不一致，请核对快照 {sid}")
                index = columns.index(DATES[code])
                for number, values in enumerate(rows, 2):
                    if not any(v is not None and v != "" for v in values):
                        continue
                    try:
                        day = business_day(values[index], book.epoch)
                    except (ValueError, IndexError, OverflowError) as exc:
                        raise ValueError(f"{code} 快照 {sid} 第{number}行 {DATES[code]} 无效") from exc
                    if start <= day <= end:
                        sheet.append(values[:len(header)])
                        count += 1
            finally:
                book.close()
        output.save(target)
    finally:
        if not sheet.closed:
            sheet.close()
        output.close()
    return count


def prepare(database, start, end, folder, *, auto_fetch=True, refresh=False):
    first, last = bounds(start, end)
    if refresh and not auto_fetch:
        raise ValueError("--refresh 与 --no-auto-fetch 不能同时使用")
    initialize(database)
    old = inventory(database, first, last)
    owners, refs, gaps = plan(first, last, [] if refresh else old)
    if gaps and not auto_fetch:
        raise ValueError(f"原始数据覆盖不足：{gaps}")
    if gaps:
        for code, lo, hi in gaps:
            print(f"补取 {code} {lo} 至 {hi}", flush=True)
            fetch(database, code, lo, hi)
        current = inventory(database, first, last)
        if refresh:
            prior = {row["snapshot_id"] for row in old}
            current = [row for row in current if row["snapshot_id"] not in prior]
        owners, refs, missing = plan(first, last, current)
        if missing:
            raise RuntimeError(f"补取后原始数据仍不完整：{missing}")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ids = dict(refs)
    counts = {}
    with connect(database) as conn:
        for code, sid in refs.items():
            restore_reference(conn, sid, folder / SOURCE_FILES[code])
        for code, days in owners.items():
            target = folder / SOURCE_FILES[code].format(month=start[:7])
            counts[code] = merge(conn, code, days, target)
            for i, sid in enumerate(dict.fromkeys(days[d] for d in sorted(days))):
                ids[f"{code}:{i}"] = sid
    return ids, {"fetched": gaps, "selected_rows": counts, "row_source": "tr_source_row"}
