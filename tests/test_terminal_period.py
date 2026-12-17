"""自定义终端回收周期。仅用本地合成数据，不连接业务数据库。"""
import hashlib
import json
from storage.terminal_recovery import encode_cell
import sqlite3
from datetime import datetime
from io import BytesIO
from unittest.mock import Mock

import pytest
from openpyxl import Workbook, load_workbook

from metrics.terminal_recovery import period as p, terminal_recovery_export_online as engine


@pytest.fixture
def db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE tr_source_snapshot(snapshot_id,dataset_code,period_start,period_end,
            etl_run_id,created_at,sha256,row_count,workbook);
        CREATE TABLE tr_source_row(snapshot_id,source_row_number,cells_json);
        CREATE TABLE tr_source_query_range(snapshot_id,query_start,query_end);
        CREATE TABLE etl_run(run_id,dataset_code,status,rows_failed);
    """)
    monkeypatch.setattr(p, "initialize", lambda _: None)
    monkeypatch.setattr(p, "connect", lambda _: conn)
    monkeypatch.setattr(p, "fetch", Mock(side_effect=AssertionError("不应联网")))
    yield conn
    conn.close()


def store_rows(db, sid, wb):
    db.execute("DELETE FROM tr_source_row WHERE snapshot_id=?", (sid,))
    db.executemany("INSERT INTO tr_source_row VALUES (?,?,?)", (
        (sid, n, json.dumps([encode_cell(v) for v in values]))
        for n, values in enumerate(wb.active.values, 1)
    ))


def seed(db, code, lo, hi, values=(), actual_end=None, status="success"):
    i = db.execute("SELECT count(*) FROM etl_run").fetchone()[0] + 1
    sid = f"s{i}"
    wb = Workbook()
    wb.active.append(["ID", p.DATES.get(code, "名称")])
    for x in values:
        wb.active.append(x)
    buf = BytesIO()
    wb.save(buf)
    blob = buf.getvalue()
    db.execute("INSERT INTO etl_run VALUES (?,?,?,0)", (sid, code, status))
    db.execute("INSERT INTO tr_source_snapshot VALUES (?,?,?,?,?,?,?,?,?)",
               (sid, code, lo, hi, sid, i, hashlib.sha256(blob).hexdigest(), 1+len(values), blob))
    store_rows(db, sid, wb)
    if actual_end:
        db.execute("INSERT INTO tr_source_query_range VALUES (?,?,?)", (sid, lo, actual_end))
    return sid


def rows(path, code):
    book = load_workbook(path / p.SOURCE_FILES[code].format(month="2026-11"))
    try:
        return [r[0] for r in list(book.active.values)[1:]]
    finally:
        book.close()


def test_overlap_inclusive_dates_and_extended_inbound(db, tmp_path):
    for code in p.SOURCE_FILES:
        seed(db, code, "2026-11-01", "2026-11-30", [
            ("early", "2026-11-27"), ("A", "2026/11/28 00:00:00"), ("old", "2026-11-29"),
            ("B", datetime(2026, 11, 30)), ("C", "2026-12-02 23:59:59"), ("late", "2026-12-03")
        ], "2026-12-03" if code == p.INBOUND else None)
    for code in (p.LINE, p.SERVICE):
        seed(db, code, "2026-12-01", "2026-12-05", [("C", "2026-12-02T23:59:59")])
    for code in p.DATES:
        seed(db, code, "2026-11-29", "2026-11-29", [("new", "2026-11-29")]*2)
        seed(db, code, "2026-11-29", "2026-11-29", status="failed")
    _, audit = p.prepare(None, "2026-11-28", "2026-12-02", tmp_path)
    assert audit["fetched"] == []
    for code in p.DATES:
        assert rows(tmp_path, code) == ["A", "new", "new", "B", "C"]


def test_partial_gaps_and_zero_day(db, tmp_path, monkeypatch):
    for code in p.SOURCE_FILES:
        seed(db, code, "2026-11-01", "2026-11-30")
        if code != p.SERVICE:
            seed(db, code, "2026-12-01", "2026-12-10")
    seed(db, p.SERVICE, "2026-12-02", "2026-12-02")
    with pytest.raises(ValueError, match="覆盖不足"):
        p.prepare(None, "2026-11-28", "2026-12-03", tmp_path, auto_fetch=False)
    monkeypatch.setattr(p, "fetch", lambda _, *args: seed(db, *args))
    _, audit = p.prepare(None, "2026-11-28", "2026-12-03", tmp_path)
    assert audit["fetched"] == [(p.SERVICE, "2026-12-01", "2026-12-01"),
                                (p.SERVICE, "2026-12-03", "2026-12-03")]
    assert sum(audit["selected_rows"].values()) == 0


def test_forced_refresh_requires_new_coverage(db, tmp_path, monkeypatch):
    for code in p.SOURCE_FILES:
        seed(db, code, "2026-11-01", "2026-11-30")
    monkeypatch.setattr(p, "fetch", lambda *args: None)
    with pytest.raises(RuntimeError, match="仍不完整"):
        p.prepare(None, "2026-11-01", "2026-11-03", tmp_path, refresh=True)


@pytest.mark.parametrize("lo,hi,months", [
    ("2026-10-01", "2026-11-30", 2), ("2026-11-01", "2026-11-03", 1),
    ("2026-12-31", "2027-01-01", 2), ("2024-02-29", "2024-02-29", 1)])
def test_split(lo, hi, months):
    _, _, gaps = p.plan(*p.bounds(lo, hi), [])
    periods = [(a, b) for c, a, b in gaps if c == p.LINE]
    assert periods[0][0] == lo and periods[-1][-1] == hi
    assert len(periods) == months and all(a[:7] == b[:7] for a, b in periods)


def test_custom_precedence_and_validation(monkeypatch):
    for args in ({}, {"start_time": "2026-11-01"}, {"end_date": "2026-11-30"},
                 {"start_time": "2026-12-01", "end_time": "2026-11-30"}):
        with pytest.raises(ValueError):
            engine.run_export(**args)
    with pytest.raises(ValueError):
        engine.validate_dates("2026-11-28", "2026-12-02")
    call = Mock()
    monkeypatch.setattr(engine, "export_database", call)
    engine.run_export("2026-11-01", "2026-11-30", start_time="2026-11-28", end_time="2026-12-02")
    assert call.call_args.args[:2] == ("2026-11-28", "2026-12-02")
    assert call.call_args.kwargs["custom"]


def test_cross_month_order_matching_with_real_engine(db, tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from storage import terminal_recovery as storage

    config = json.loads((Path(engine.SCRIPT_DIR).parents[1] / "config/raw_columns.json").read_text(encoding="utf8"))
    samples = {
        p.LINE: {"工单号": "A001", "地市": "杭州", "区县": "上城", "业务类型": "互联网专线",
                 "工单结束时间": "2026-11-29 12:00:00"},
        p.INBOUND: {"关联单据号": "A001", "地市": "杭州", "区县": "上城", "操作类型": "拆机物资拆回",
                    "物料名称": "测试设备", "总数量": 5, "确认时间": "2026-12-02 23:59:59"},
        p.NAMES: {"物料名称": "测试设备", "划分类型": "ONU"},
        p.BASE: {"物料名称": "测试设备", "物料基准ID": "M001", "分类": "终端"},
    }
    for code in p.SOURCE_FILES:
        sid = seed(db, code, "2026-11-01", "2026-12-31")
        wb = Workbook()
        headers = config[code]["headers"]
        wb.active.append(headers)
        if code in samples:
            wb.active.append([samples[code].get(h.strip()) for h in headers])
        buf = BytesIO()
        wb.save(buf)
        blob = buf.getvalue()
        store_rows(db, sid, wb)
        db.execute("UPDATE tr_source_snapshot SET workbook=?,row_count=?,sha256=? WHERE snapshot_id=?",
                   (blob, wb.active.max_row, hashlib.sha256(blob).hexdigest(), sid))
    monkeypatch.setattr(storage, "source_run_ids", lambda _, ids: list(ids.values()))
    path, stats = engine.run_export(start_time="2026-11-28", end_time="2026-12-02",
                                    auto_fetch=False, mode="file", output_dir=tmp_path)
    assert path.name == "终端回收率汇总表_2026-11-28_2026-12-02.xlsx"
    report = json.loads(Path(stats["json_file"]).read_text(encoding="utf8"))
    assert report["period_end"] == "2026-12-02"
    assert [r["metric_value"] for r in report["results"] if r["dimension_type"] == "city_business"
            and r["dimension"]["label"] == "杭州·ONU" and r["dimension"]["column"] == "互联网专线"] == [5]


def test_inbound_only_fetch_uses_exact_gap(monkeypatch):
    import requests
    from collector.integration import integration_dismantle as api
    session = requests.Session()
    monkeypatch.setattr(requests, "Session", lambda: session)
    monkeypatch.setattr(api, "login", lambda *args: session)
    monkeypatch.setattr(api, "extract_token", lambda _: "token")
    inbound, save = Mock(return_value=True), Mock()
    monkeypatch.setattr(api, "export_inbound", inbound)
    monkeypatch.setattr(api, "finish_exports", save)
    monkeypatch.setattr(api, "export_outbound", Mock(side_effect=AssertionError("不能补出库")))
    p.fetch(None, p.INBOUND, "2026-11-28", "2026-11-30")
    assert inbound.call_args.args[2:5] == ("2026-11", "2026-11-28", "2026-11-30")
    assert list(save.call_args.args[0]) == [p.INBOUND]
    assert save.call_args.kwargs["inbound_end"] == "2026-11-30"


def test_historical_service_filter():
    from collector.eoms.eoms_export_qiwan_auto_login import build_export_variables
    args = ("2025-12-31 00:00:00", "2025-12-31 23:59:59", "全量")
    variables, _ = build_export_variables(*args, historical=True)
    params = variables[2]["params"]
    assert "beginCreateTime" not in params
    assert (params["beginFinishTime"], params["endFinishTime"]) == args[:2]
    assert "beginCreateTime" in build_export_variables(*args)[0][2]["params"]


def test_hangzhou_corrected_database_values_override_archived_excel(db, tmp_path):
    for code in p.SOURCE_FILES:
        if code != p.INBOUND:
            seed(db, code, "2026-11-01", "2026-11-30")
    archived = [485754436, 48575443, 48575443, 48575443, 48575443]
    assert sum(archived) == 680056208
    sid = seed(db, p.INBOUND, "2026-11-01", "2026-11-30",
               [(q, "2026-11-03 19:57:56") for q in archived])
    db.execute("UPDATE tr_source_row SET cells_json=? WHERE snapshot_id=? AND source_row_number=1",
               (json.dumps(["总数量", "确认时间"]), sid))
    db.execute("UPDATE tr_source_row SET cells_json=? WHERE snapshot_id=? AND source_row_number>1",
               (json.dumps([1, "2026-11-03 19:57:56"]), sid))
    _, audit = p.prepare(None, "2026-11-01", "2026-11-03", tmp_path, auto_fetch=False)
    assert audit["row_source"] == "tr_source_row"
    assert rows(tmp_path, p.INBOUND) == [1]*5


@pytest.mark.parametrize("code", [p.INBOUND, p.BASE])
def test_missing_database_rows_do_not_revert_to_excel(db, tmp_path, code):
    for source in p.SOURCE_FILES:
        sid = seed(db, source, "2026-11-01", "2026-11-30", [(9, "2026-11-03")])
        if code == source:
            db.execute("DELETE FROM tr_source_row WHERE snapshot_id=? AND source_row_number=2", (sid,))
    with pytest.raises(ValueError, match="行数不一致"):
        p.prepare(None, "2026-11-01", "2026-11-03", tmp_path, auto_fetch=False)
