"""Exercise the real summary, storage mapping and city reader without a live MySQL server."""
import sqlite3
from unittest.mock import patch

import pytest
from openpyxl import Workbook

from metrics.terminal_recovery import terminal_recovery_export_online as engine
from metrics.terminal_recovery.bycity import terminal_recovery_metrics_by_city as legacy
from metrics.terminal_recovery.city_business import read_city
from metrics.terminal_recovery.report import read_report
from storage.metric_results import insert_results


@pytest.fixture
def summary(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.title = engine.MATCHED_RETURN_SHEET
    sheet.append(["地市", "型号匹配", "业务类别2", "总数量"])
    sheet.append(["杭州市", "ONU", "互联网专线", 3])
    sheet.append(["杭州", "ONU", "互联网专线", 4])
    sheet.append(["湖州", "ONU", "互联网专线", 2])
    sheet.append(["杭州", "ONU", "未分类", 10])
    sheet.append(["杭州", "其他设备", "互联网专线", 12])
    cities = book.create_sheet(engine.CITY_SUMMARY_SHEET)
    cities.append(["地市", "应拆回设备数", "已拆回设备数量", "终端回收率"])
    cities.append(["杭州", 30, 29, "=IFERROR(G2/F2,0)"])
    detail = engine.build_detail_summary_sheet(book)
    file = tmp_path / "summary.xlsx"
    book.save(file)
    report = read_report(file, "2026-11-01", "2026-11-30", [], [])
    return report["results"] + detail["city_business_rows"], detail


def test_full_matrix_and_exclusions(summary):
    rows, detail = summary
    matrix = {(r["dimension"]["label"], r["dimension"]["column"]): r["metric_value"]
              for r in rows if r["dimension_type"] == "city_business"}
    assert len(matrix) == 385
    assert matrix["杭州·ONU", "互联网专线"] == 7
    assert matrix["湖州·ONU", "互联网专线"] == 2
    assert matrix["舟山·ONU", "互联网专线"] == 0
    assert sum(matrix.values()) == detail["business_grand_total"] == 9
    assert detail["city_grand_total"] == 19
    quality = detail["city_business_quality"]
    assert quality["unclassified_business_by_city_device"] == {"杭州·ONU": 10}
    assert quality["excluded_rows_by_field"] == {"型号匹配": 1, "业务类别2": 1}


@pytest.fixture
def db(summary):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE metric_run(metric_run_id,metric_code,metric_version,period_start,period_end,status,started_at);
        CREATE TABLE result_terminal_recovery(result_id INTEGER PRIMARY KEY,metric_run_id,metric_code,
            dimension_type,dimension_value,numerator,denominator,metric_value);
        INSERT INTO metric_run VALUES ('one','terminal_recovery','4.0','2026-11-01','2026-11-30','success',1);
    """)
    rows, _ = summary
    for city in ("杭州市", "湖州"):
        rows.append(dict(rows[0], dimension_type="district_summary",
                         dimension={"label": city + "·城区", "column": "终端回收率"}))
    insert_results(conn, "terminal_recovery", "one", rows)
    yield conn
    conn.close()


def test_city_selection_and_read_only_compatibility(db):
    with patch.object(legacy, "connect", return_value=db):
        result = legacy.run(None, "2026-11", "杭州市", mode="database")
    assert result["metric_run_id"] == "one"
    assert db.execute("SELECT COUNT(*) FROM metric_run").fetchone()[0] == 1
    rows = result["results"]
    assert [r["dimension"]["label"] for r in rows if r["dimension_type"] == "district_summary"] == ["杭州·城区"]
    matrix = [r for r in rows if r["dimension_type"] == "city_business"]
    assert len(matrix) == 35
    assert all(r["dimension"]["label"].startswith("杭州·") for r in matrix)
    assert sum(r["metric_value"] for r in matrix) == 7


@pytest.mark.parametrize("change", [
    "INSERT INTO metric_run VALUES ('two','terminal_recovery','3.0','2026-11-01','2026-11-30','success',2)",
    "UPDATE result_terminal_recovery SET metric_value=NULL WHERE dimension_type='city_business'",
    "DELETE FROM result_terminal_recovery WHERE dimension_type='city_business' AND dimension_value LIKE '%ONU%'",
])
def test_incomplete_run_never_falls_back_or_fills_zeros(db, change):
    db.execute(change)
    with pytest.raises(RuntimeError, match="省级终端回收"):
        read_city(db, "2026-11-01", "2026-11-30", "杭州")


@pytest.mark.parametrize("mode", ["file", "database", "both"])
def test_single_provincial_publication(tmp_path, summary, mode):
    import json
    from pathlib import Path

    _, detail = summary
    audit = tmp_path / "audit.json"
    audit.write_text("{}")
    stats = {"detail_summary_counts": detail, "city_scope_audit_file": str(audit),
             "city_scope_excluded_count": 0}
    with (
        patch.object(engine, "export", return_value=(tmp_path / "summary.xlsx", stats)) as export,
        patch("storage.terminal_recovery.restore_sources", return_value=[]) as restore,
        patch("storage.terminal_recovery.source_run_ids", return_value=["source"]),
        patch("metrics.terminal_recovery.districts.resolve_mapping"),
        patch("metrics.terminal_recovery.districts.load_mapping"),
        patch("metrics.terminal_recovery.districts.build_district_report", return_value={"rows": []}),
        patch("metrics.installation.common.save_metric", return_value="one") as save,
    ):
        _, result = engine.run_export("2026-11-01", "2026-11-30", mode=mode, output_dir=tmp_path / "out")
    restore.assert_called_once()
    export.assert_called_once()
    if mode == "file":
        save.assert_not_called()
    else:
        save.assert_called_once()
        report = save.call_args.args[1]
        assert report["metric_code"] == "terminal_recovery"
        assert report["metric_version"] == "4.0"
        assert sum(r["dimension_type"] == "city_business" for r in report["results"]) == 385
    if mode != "database":
        data = json.loads(Path(result["json_file"]).read_text(encoding="utf8"))
        assert data["city_business_quality"]["city_count"] == 11
        assert sum(r["dimension_type"] == "city_business" for r in data["results"]) == 385


def test_monthly_reader_skips_full_month_custom_result(db):
    db.execute("INSERT INTO metric_run VALUES ('range','terminal_recovery','4.0-range',"
               "'2026-11-01','2026-11-30','success',2)")
    run, _ = read_city(db, "2026-11-01", "2026-11-30", "杭州")
    assert run["metric_run_id"] == "one"
