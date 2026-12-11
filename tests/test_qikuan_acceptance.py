from contextlib import contextmanager
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

PROJECT = Path(__file__).resolve().parents[1]
REPO = PROJECT if (PROJECT / "config/datasets.py").exists() else Path("D:/MonthlyReport")
sys.path.insert(0, str(REPO))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


collector = load_module("qikuan_acceptance_under_test", PROJECT / "collector/orchestration/fetch_qikuan_acceptance.py")
storage = load_module("qikuan_acceptance_storage_under_test", PROJECT / "storage/qikuan_acceptance.py")


def raw(order="00001", time="2026-10-26 12:30:00", status="已退单", reason="用户原因"):
    row = {field: None for _, field in collector.FIELDS}
    row.update(city="杭州市", county="上城区", service_type="jpkd", crm_no="12345678901234567",
               networkorder_no=order, cell="=浙江省杭州市上城区测试路", first_send_time=time,
               order_status=status, first_level_problem=reason, order_type="A03")
    return row


def excel_bytes(rows, bad_header=False):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([collector.TITLE])
    sheet.append(collector.HEADERS if not bad_header else ["不正确表头"])
    for row in rows:
        sheet.append([row[field] for _, field in collector.FIELDS])
    # 地址以 = 开头，源报表应是普通文本。
    for index in range(3, len(rows) + 3):
        sheet.cell(index, 7).data_type = "s"
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


class Response:
    def __init__(self, content=None, body=None, status=200):
        self.content, self.body, self.status_code = content, body, status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def json(self):
        return self.body

    def iter_content(self, chunk_size):
        yield self.content


class Session:
    def __init__(self, exports, counts=None):
        self.exports, self.counts, self.calls = exports, counts or {}, []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if "json" in kwargs:
            start = kwargs["json"]["start_time"]
            value = self.counts.get(start, len(self.exports[start]))
            if isinstance(value, list):
                value = value.pop(0)
            return Response(body={"success": True, "data": {"count": value}})
        params = json.loads(kwargs["data"]["params"])
        value = self.exports[params["start_time"]]
        return Response(content=value if isinstance(value, bytes) else excel_bytes(value))


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def session(self):
        return Session({"2026-10-26": [raw(), raw("00002", status="已归档", reason=None)],
                        "2026-11-11": [raw("00003", "2026-11-25 23:59:59", "已撤单")]})

    def run_collect(self, session=None, **kwargs):
        return collector.collect("2026-10-26", "2026-11-25", output_dir=self.directory,
                                 token="test-only", session=session or self.session(), **kwargs)

    def test_two_business_slices_and_wire_boundaries(self):
        self.assertEqual(collector.split_period("2026-10-26", "2026-11-25"),
                         [("2026-10-26", "2026-11-10"), ("2026-11-11", "2026-11-25")])
        self.assertEqual(collector.split_period("2026-11-01", "2026-11-01"),
                         [("2026-11-01", "2026-11-01")])
        self.assertEqual(collector.request_params("2026-10-26", "2026-11-10", "exclusive")["end_time"], "2026-11-11")
        self.assertEqual(collector.request_params("2026-10-26", "2026-11-10", "inclusive")["end_time"], "2026-11-10")

    def test_merge_preserves_denominator_status_aliases_and_identifier_text(self):
        session = self.session()
        result = self.run_collect(session, mode="file")
        workbook = load_workbook(result["standard_file"], read_only=True, data_only=False)
        values = list(workbook["Sheet1"].values)
        self.assertEqual(len(values) - 1, 3)
        self.assertEqual([row[values[0].index("OP_REMARK")] for row in values[1:]],
                         ["退单完成", "已归档", "撤单完成"])
        self.assertEqual(values[1][4], "00001")
        self.assertEqual(values[1][3], "12345678901234567")
        self.assertEqual(workbook["Sheet1"].cell(2, 7).data_type, "s")
        workbook.close()
        exports = [kwargs for url, kwargs in session.calls if url.endswith("/export")]
        self.assertEqual(len(exports), 2)
        self.assertEqual([json.loads(item["data"]["params"])["end_time"] for item in exports], ["2026-11-11", "2026-11-26"])
        self.assertTrue(exports[0]["data"]["HeaderTitle"].endswith(";#;"))
        manifest_text = Path(result["manifest"]).read_text("utf-8")
        self.assertNotIn("test-only", manifest_text)
        self.assertEqual(json.loads(manifest_text)["row_count"], 3)

    def test_both_saves_once_after_both_exports_validated(self):
        calls = []
        result = self.run_collect(mode="both", save=lambda manifest, records: calls.append((manifest, records)))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0]["status"], "success")
        self.assertEqual(len(calls[0][1]), 3)
        self.assertEqual(len(list(Path(result["manifest"]).parent.glob("part*.xls"))), 2)

    def test_database_keeps_calculator_input_but_cleans_downloads(self):
        result = self.run_collect(mode="database", save=lambda manifest, records: None)
        self.assertTrue(Path(result["standard_file"]).is_file())
        self.assertFalse(list(Path(result["manifest"]).parent.glob("part*.xls")))

    def test_second_export_failure_does_not_save_half_batch(self):
        session = self.session()
        session.exports["2026-11-11"] = b'{"code":401}'
        session.counts["2026-11-11"] = 1
        calls = []
        with self.assertRaisesRegex(RuntimeError, "未返回 Excel"):
            self.run_collect(session, mode="both", save=lambda *args: calls.append(args))
        self.assertEqual(calls, [])
        self.assertEqual(json.loads(next(self.directory.rglob("manifest.json")).read_text("utf-8"))["status"], "failed")
        self.assertFalse(list(self.directory.rglob("*.part")))

    def test_count_changes_stop_before_save(self):
        session = self.session()
        session.counts["2026-10-26"] = [2, 3]
        with self.assertRaisesRegex(ValueError, "总数变化"):
            self.run_collect(session, mode="both", save=lambda *args: self.fail("不得入库"))

    def test_wrong_dates_are_not_silently_filtered(self):
        session = self.session()
        session.exports["2026-10-26"][0]["first_send_time"] = "2026-10-25 10:00:00"
        with self.assertRaisesRegex(ValueError, "工单受理时间不在本批"):
            self.run_collect(session, mode="file")

    def test_cross_batch_duplicate_stops_but_same_batch_rows_are_preserved(self):
        session = self.session()
        session.exports["2026-11-11"][0]["networkorder_no"] = "00001"
        with self.assertRaisesRegex(ValueError, "两批出现相同工单号"):
            self.run_collect(session, mode="file")
        session = self.session()
        session.exports["2026-10-26"][1]["networkorder_no"] = "00001"
        result = self.run_collect(session, mode="file")
        manifest = json.loads(Path(result["manifest"]).read_text("utf-8"))
        self.assertEqual(result["row_count"], 3)
        self.assertEqual(manifest["parts"][0]["duplicate_order_extra_rows"], 1)

    def test_xls_limit_checked_before_export(self):
        session = self.session()
        session.counts["2026-10-26"] = 65535
        with self.assertRaisesRegex(ValueError, "超过传统 XLS 容量"):
            self.run_collect(session, mode="file")
        self.assertEqual(len(session.calls), 1)

    def test_missing_credentials_and_unknown_city_reason_fail(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "GDDL_TOKEN"):
                collector.collect("2026-10-26", "2026-11-25", output_dir=self.directory)
        for field, value, error in [("city", "郑州市", "浙江 11 地市"),
                                    ("first_level_problem", None, "一级原因")]:
            session = self.session()
            session.exports["2026-10-26"][0][field] = value
            with self.assertRaisesRegex(ValueError, error):
                self.run_collect(session, mode="file")

    def test_original_two_calculators_accept_standard_file_without_code_changes(self):
        result = self.run_collect(mode="file")
        for name, expected in [("rate", 1), ("reasons", 2)]:
            path = REPO / f"skills/calculate-manual-qikuan-withdrawal-{name}/scripts/calculate.py"
            sys.path.insert(0, str(path.parent))
            calculator = load_module("unchanged_qikuan_" + name, path)
            records = calculator.iter_records(Path(result["standard_file"]), "Sheet1", collector.ALIASES)
            calculated = calculator.calculate(records, result["standard_file"], "Sheet1", "2026-11", include_county=False)
            values = calculated["ppt_overlay"]["qikuanWithdrawal"]
            self.assertEqual(values["acceptedTotal"], 3)
            self.assertEqual(values["withdrawalTotal"], expected)


class StorageTests(unittest.TestCase):
    def test_save_rows_and_batch_share_transaction_and_keep_duplicate_orders(self):
        events = []
        count = 2

        class Connection:
            def executescript(self, sql):
                events.append("ddl")

            def execute(self, sql, params=None):
                events.append("count" if sql.startswith("SELECT") else "insert_batch")
                return self

            def executemany(self, sql, params):
                self.values = params
                self.assertions = (len(params), [row[3] for row in params])
                events.append(self.assertions)

            def fetchone(self):
                return {"n": count}

        @contextmanager
        def connection():
            events.append("begin")
            try:
                yield Connection()
                events.append("commit")
            except Exception:
                events.append("rollback")
                raise

        record = {"part_number": 1, "source_row_number": 3, "raw": raw(),
                  "OP_REMARK": "退单完成", "FIRST_LEVEL_PROBLEM": "用户原因"}
        records = [record, {**record, "source_row_number": 4}]
        manifest = {"batch_id": "a" * 32, "status": "success", "row_count": 2,
                    "parts": [{"row_count": 2}], "period_start": "2026-10-26",
                    "period_end": "2026-11-25", "captured_at": "2026-12-08T01:00:00Z", "standard_sha256": "0" * 64}
        with patch.object(storage, "connect", connection):
            storage.save_batch(manifest, records)
            self.assertEqual(events.count("commit"), 2)
            self.assertIn((2, ["00001", "00001"]), events)
            events.clear()
            count = 1
            with self.assertRaisesRegex(ValueError, "回滚"):
                storage.save_batch(manifest, records)
            self.assertEqual(events[-1], "rollback")


if __name__ == "__main__":
    unittest.main()
