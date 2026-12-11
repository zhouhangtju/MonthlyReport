"""编排企宽全部受理明细：两批导出、合并、兼容原企宽撤退单算数输入。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

BASE_URL = "http://188.103.124.75:9527"
REPORT_ID = "data_share_jpkd_report_statics"
TITLE = "【企业宽带业务统计报表】查询结果"
# 顺序沿用平台报表配置；兼容字段只在合并文件中增加。
FIELDS = (
    ("地市", "city"), ("区县", "county"), ("业务类型", "service_type"),
    ("CRM工单号", "crm_no"), ("工单号", "networkorder_no"),
    ("用户名称", "custom_name"), ("用户地址", "cell"), ("用户账号", "account"),
    ("工单类型", "order_type"), ("工单受理时间", "first_send_time"),
    ("设备信息", "device_info"), ("设备序列号", "device_serial_no"),
    ("设备型号", "device_sn"), ("工单状态", "order_status"),
    ("工单竣工时间", "end_time"), ("工单退单时间", "cancel_time"),
    ("退单一级原因", "first_level_problem"), ("是否融合业务", "isintegration"),
    ("融合业务关联工单号", "related_order_no"), ("退单二级原因", "second_level_problem"),
)
HEADERS = [label for label, _ in FIELDS]
ALIASES = ["CITY", "CELL", "OP_REMARK", "FIRST_LEVEL_PROBLEM"]
CITIES = {"杭州", "湖州", "嘉兴", "宁波", "绍兴", "金华", "衢州", "温州", "台州", "丽水", "舟山"}
REASONS = {"用户原因", "前台原因", "建设原因", "其他原因", "网络原因"}
STATUS_MAP = {"已退单": "退单完成", "已撤单": "撤单完成"}
XLS_DETAIL_LIMIT = 65534  # 65536 行扣除标题、表头。


def log(message):
    print(message, file=sys.stderr, flush=True)


def iso_date(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)):
        raise ValueError("时间格式必须为 YYYY-MM-DD")
    return date.fromisoformat(value)


def split_period(start_time, end_time):
    """用户日期包含首尾；按自然日均分，较长的一批在前。"""
    start, end = iso_date(start_time), iso_date(end_time)
    days = (end - start).days + 1
    if days < 1:
        raise ValueError("start_time 不能晚于 end_time")
    if days == 1:
        return [(start.isoformat(), end.isoformat())]
    middle = start + timedelta(days=(days + 1) // 2 - 1)
    return [(start.isoformat(), middle.isoformat()),
            ((middle + timedelta(days=1)).isoformat(), end.isoformat())]


def request_params(start, end, end_boundary):
    if end_boundary not in {"exclusive", "inclusive"}:
        raise ValueError("end_boundary 必须为 exclusive 或 inclusive")
    # 样本返回 end_time 前一日的数据；默认右开，可显式选择含结束日的接口。
    wire_end = iso_date(end) + timedelta(days=end_boundary == "exclusive")
    return {"time_type": "day", "start_time": start, "end_time": wire_end.isoformat(),
            "finish_start_time": "", "finish_end_time": "",
            "create_start_at_time": "", "create_end_at_time": "",
            "submit_start_at_time": "", "submit_end_at_time": "",
            "id": REPORT_ID, "city": ""}


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, data):
    partial = path.with_suffix(path.suffix + ".part")
    partial.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    partial.replace(path)


def check_response(response):
    if response.status_code in {401, 403}:
        raise RuntimeError("编排认证失效或无权限，请重新登录并更新本机 Token/Cookie 后重跑")
    if response.status_code != 200:
        raise RuntimeError(f"编排接口请求失败，HTTP {response.status_code}")


def query_count(session, params, headers, timeout):
    query = {**params, "pageSize": 1, "pageNumber": 1, "sort": "create_time",
             "queryType": "select", "order": "desc"}
    with session.post(BASE_URL + "/PSM/bus/sml/query/" + REPORT_ID + "-search",
                      json=query, headers=headers, timeout=timeout) as response:
        check_response(response)
        try:
            body = response.json()
            count = body["data"]["count"]
            if body.get("success") is False or isinstance(count, bool):
                raise ValueError
            count = int(str(count))
            if count < 0:
                raise ValueError
            return count
        except (ValueError, TypeError, KeyError, AttributeError):
            # 不回显响应体，其中可能包含登录票据或用户资料。
            raise RuntimeError("编排查询未返回有效总记录数，请检查登录态和报表权限") from None


def download(session, params, headers, path, timeout):
    form = {"FileTitle": TITLE, "params": json.dumps({**params, "exportType": "xls",
            "ifId": REPORT_ID + "-search-export"}, ensure_ascii=False),
            "HeaderTitle": "".join(f"{label},#,{field},#,;#;" for label, field in FIELDS)}
    partial = path.with_suffix(path.suffix + ".part")
    try:
        with session.post(BASE_URL + "/PSM/bus/sml/export/export", data=form,
                          headers=headers, stream=True, timeout=timeout) as response:
            check_response(response)
            with partial.open("wb") as output:
                for chunk in response.iter_content(chunk_size=65536):
                    if chunk:
                        output.write(chunk)
        with partial.open("rb") as stream:
            signature = stream.read(8)
        if not (signature.startswith(b"\xd0\xcf\x11\xe0") or signature.startswith(b"PK\x03\x04")):
            raise RuntimeError("编排导出未返回 Excel，请更新登录态或检查导出任务；未保存为正式文件")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def cell_value(value):
    if value is None or value == "":
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def workbook_rows(path):
    with Path(path).open("rb") as stream:
        signature = stream.read(8)
    if signature.startswith(b"\xd0\xcf\x11\xe0"):
        import xlrd
        workbook = xlrd.open_workbook(path)
        try:
            sheet = workbook.sheet_by_index(0)
            for row_index in range(sheet.nrows):
                values = []
                for cell in sheet.row(row_index):
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate_as_datetime(value, workbook.datemode)
                    values.append(value)
                yield row_index + 1, values
        finally:
            workbook.release_resources()
    else:
        with Path(path).open("rb") as stream:
            workbook = load_workbook(stream, read_only=True, data_only=False)
            try:
                sheet = workbook.worksheets[0]
                sheet.reset_dimensions()
                for row_index, row in enumerate(sheet.iter_rows(), 1):
                    if any(cell.data_type in {"f", "e"} for cell in row):
                        raise ValueError(f"源文件第 {row_index} 行含公式或错误值，无法作为原始明细")
                    yield row_index, [cell.value for cell in row]
            finally:
                workbook.close()


def read_export(path, start, end, part_number):
    records, numeric_crm_rows, seen = [], [], Counter()
    first, last = iso_date(start), iso_date(end)
    found = False
    for row_number, values in workbook_rows(path):
        if not found:
            labels = [str(value).strip() if value is not None else "" for value in values]
            while labels and not labels[-1]:
                labels.pop()
            if labels == HEADERS:
                found = True
                continue
            if row_number >= 2:
                raise ValueError("报表前两行未找到预期的 20 列表头")
            continue
        if not any(value not in (None, "") for value in values):
            continue
        if any(value not in (None, "") for value in values[len(FIELDS):]):
            raise ValueError(f"第 {row_number} 行含未识别的附加列")
        raw = {field: cell_value(values[i]) if i < len(values) else None
               for i, (_, field) in enumerate(FIELDS)}
        city = re.sub(r"\s+", "", raw["city"] or "").removesuffix("市")
        if city not in CITIES:
            raise ValueError(f"第 {row_number} 行不属于浙江 11 地市")
        order = raw["networkorder_no"]
        if not order or not order.strip():
            raise ValueError(f"第 {row_number} 行工单号为空")
        if not raw["order_status"] or not raw["order_status"].strip():
            raise ValueError(f"第 {row_number} 行工单状态为空")
        try:
            timestamp = datetime.fromisoformat(raw["first_send_time"] or "")
            if timestamp.tzinfo is not None or not first <= timestamp.date() <= last:
                raise ValueError
        except ValueError:
            raise ValueError(f"第 {row_number} 行工单受理时间不在本批 {start} 至 {end} 内或格式无效") from None
        status = re.sub(r"\s+", "", raw["order_status"])
        if status in STATUS_MAP and re.sub(r"\s+", "", raw["first_level_problem"] or "") not in REASONS:
            raise ValueError(f"第 {row_number} 行撤退单一级原因为空或不属于原算数支持的五类")
        crm_value = values[3] if len(values) > 3 else None
        if isinstance(crm_value, (int, float)) and abs(crm_value) >= 10**15:
            numeric_crm_rows.append(row_number)
        seen[order.strip()] += 1
        records.append({"part_number": part_number, "source_row_number": row_number,
                        "raw": raw, "CITY": raw["city"], "CELL": raw["cell"],
                        "OP_REMARK": STATUS_MAP.get(status, raw["order_status"]),
                        "FIRST_LEVEL_PROBLEM": raw["first_level_problem"]})
    if not found:
        raise ValueError("报表缺少预期表头")
    return records, {"row_count": len(records), "duplicate_order_extra_rows": sum(n - 1 for n in seen.values()),
                     "numeric_long_crm_count": len(numeric_crm_rows),
                     "numeric_long_crm_source_rows_first20": numeric_crm_rows[:20]}


def write_standard(path, records):
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Sheet1")
    sheet.append(HEADERS + ALIASES)
    for record in records:
        values = [record["raw"][field] for _, field in FIELDS] + [record[key] for key in ALIASES]
        # 明确写为文本，防止账号、工单号以及等号开头的地址被解释为数字或公式。
        cells = []
        for value in values:
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)
    partial = path.with_suffix(".xlsx.part")
    try:
        workbook.save(partial)
        partial.replace(path)
    finally:
        workbook.close()
        partial.unlink(missing_ok=True)


def collect(start_time, end_time, *, mode="both", output_dir=Path("data/raw/orchestration/qikuan_acceptance"),
            token=None, cookie=None, end_boundary="exclusive", timeout=180, session=None, save=None):
    periods = split_period(start_time, end_time)
    if mode not in {"file", "database", "both"}:
        raise ValueError("mode 必须为 file、database 或 both")
    if timeout <= 0:
        raise ValueError("timeout 必须大于 0")
    # 与现有编排取数一致，从显式参数、环境变量读取有效登录态，不另行登录。
    token = token or os.getenv("GDDL_TOKEN") or os.getenv("GDDL_ZYTOKEN")
    cookie = cookie or os.getenv("GDDL_COOKIE")
    if not token and not cookie:
        raise ValueError("请先按现有编排登录方式设置 GDDL_TOKEN 或 GDDL_COOKIE；也兼容 GDDL_ZYTOKEN")
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
    if token:
        headers.update({"authorization": token, "token": token})
    if cookie:
        headers["Cookie"] = cookie
    owned = session is None
    if owned:
        import requests
        session = requests.Session()
    batch_id = uuid.uuid4().hex
    directory = Path(output_dir) / f"{start_time}_{end_time}" / batch_id
    directory.mkdir(parents=True, exist_ok=False)
    manifest_path = directory / "manifest.json"
    manifest = {"schema_version": "1.0", "batch_id": batch_id, "status": "running",
                "period_start": start_time, "period_end": end_time, "date_basis": "工单受理时间",
                "end_boundary": end_boundary, "mode": mode,
                "captured_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"), "parts": [],
                "status_mapping": STATUS_MAP, "deduplication": "none; retain all source detail rows",
                "state_basis": "平台采集时的最新工单状态，不代表统计期末冻结状态"}
    write_json(manifest_path, manifest)
    try:
        records = []
        order_parts = {}
        for number, (start, end) in enumerate(periods, 1):
            params = request_params(start, end, end_boundary)
            part = {"part_number": number, "period_start": start, "period_end": end,
                    "request_start_time": params["start_time"], "request_end_time": params["end_time"]}
            manifest["parts"].append(part)
            log(f"[企宽取数 {number}/{len(periods)}] 查询 {start} 至 {end} 总记录数……")
            part["query_count_before"] = count = query_count(session, params, headers, timeout)
            if count > XLS_DETAIL_LIMIT:
                raise ValueError(f"第 {number} 批 {count} 条超过传统 XLS 容量 {XLS_DETAIL_LIMIT}，请缩小本次起止范围")
            path = directory / f"part{number}_{start}_{end}.xls"
            log(f"[企宽取数 {number}/{len(periods)}] 导出 {count:,} 条……")
            download(session, params, headers, path, timeout)
            part.update(file=path.name, sha256=sha256(path))
            rows, audit = read_export(path, start, end, number)
            part.update(audit)
            part["query_count_after"] = query_count(session, params, headers, timeout)
            if len(rows) != count or part["query_count_after"] != count:
                raise ValueError(f"第 {number} 批导出行数与查询总数不一致或导出期间总数变化，请重跑；尚未入库")
            for record in rows:
                order = record["raw"]["networkorder_no"].strip()
                if order in order_parts and order_parts[order] != number:
                    raise ValueError("两批出现相同工单号，需核对日期边界；未静默去重，尚未入库")
                order_parts[order] = number
            records.extend(rows)
            write_json(manifest_path, manifest)
        # 若整期无数据，必须明确排查，不发布空结果冒充本月数据。
        if not records:
            raise ValueError("本周期没有有效明细，请核对日期、权限和登录态；尚未入库")
        standard = directory / f"企宽全部受理明细_{start_time}_{end_time}.xlsx"
        log(f"[企宽合并] 共 {len(records):,} 条，生成原算数兼容文件……")
        write_standard(standard, records)
        manifest.update(row_count=len(records), standard_file=standard.name,
                        standard_sha256=sha256(standard),
                        status_counts=dict(Counter(r["raw"]["order_status"] for r in records)),
                        source_files_retained=mode != "database")
        if mode != "file":
            if save is None:
                from storage.qikuan_acceptance import save_batch
                save = save_batch
            log("[企宽入库] 两批校验通过，写入同一批次……")
            published = {**manifest, "status": "success"}
            save(published, records)
        # database 模式仍保留标准输入和清单，原算数脚本无需改为数据库读取。
        if mode == "database":
            for part in manifest["parts"]:
                try:
                    (directory / part["file"]).unlink(missing_ok=True)
                except OSError:
                    # 数据已提交，下载件清理失败不能把已入库批次误标为失败。
                    manifest.setdefault("cleanup_pending", []).append(part["file"])
        manifest["status"] = "success"
        write_json(manifest_path, manifest)
        return {"batch_id": batch_id, "row_count": len(records), "mode": mode,
                "standard_file": str(standard.resolve()), "manifest": str(manifest_path.resolve()),
                "database_tables": [] if mode == "file" else ["qikuan_acceptance_batch", "qikuan_acceptance_order"]}
    except Exception as exc:
        manifest.update(status="failed", error_type=type(exc).__name__)
        write_json(manifest_path, manifest)
        raise
    finally:
        if owned:
            session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-time", "--start_time", "--start-date", dest="start_time", required=True)
    parser.add_argument("--end-time", "--end_time", "--end-date", dest="end_time", required=True)
    parser.add_argument("--mode", choices=("file", "database", "both"), default="both")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/orchestration/qikuan_acceptance"))
    parser.add_argument("--token", help="优先使用 GDDL_TOKEN 环境变量，避免凭证进入命令历史")
    parser.add_argument("--cookie", help="优先使用 GDDL_COOKIE 环境变量")
    parser.add_argument("--end-boundary", choices=("exclusive", "inclusive"), default="exclusive",
                        help="平台结束日含义，默认不包含结束日，脚本自动加一天；用户日期始终包含首尾")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    try:
        result = collect(**vars(args))
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, f"取数失败：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
