import os
import json
import subprocess
import sys
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
from metrics.opening import withdrawal as w
from config.report_periods import integration_opening_period
from storage.raw_tables import source_columns


class SourcesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        self.period = integration_opening_period("2026-11")
        self.path = Path("data/raw/integration/integration_opening/售中开通工单_2026-10-26_至_2026-11-25.xlsx")
        self.path.parent.mkdir(parents=True)
        self.cols = source_columns(w.DATASET_CODE)
        self.rows = [
            dict(工单号=str(i), 工单主题="正式", 地市=city, 工单类型="开通", 工单数据来源="二编",
                 工单状态=status, 工单结束时间="2026-11-25 18:00:00", 派单时间="2026-11-10",
                 业务类型="互联网专线", 区县="西湖区")
            for i, (city, status) in enumerate([("杭州市", "已完成"), ("杭州", "已驳回"), ("宁波", "已撤单")])]
        self.write(self.rows + self.rows[:1])
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = lambda cur, values: dict(zip([d[0] for d in cur.description], values))
        db.executescript("""
            CREATE TABLE etl_run(run_id,dataset_code,status,started_at);
            INSERT INTO etl_run VALUES ('a','integration_opening','success','2026-12-01');
            CREATE TABLE metric_run(metric_run_id,metric_code,metric_version,period_start,period_end,
                                    started_at,status,source_runs,finished_at,error_message);
            CREATE TABLE result_opening_withdrawal(metric_run_id,metric_code,dimension_type,
                                    dimension_value,numerator,denominator,metric_value);
            CREATE TABLE ads_metric_detail(metric_run_id,metric_code,detail_role,source_dataset_code,
                                    source_record_id,dimension_value,detail_data);
        """)
        db.execute("CREATE TABLE integration_opening (" + ",".join(f"`{col}`" for col in self.cols) + ")")
        db.executemany("INSERT INTO integration_opening VALUES (" + ",".join("?" for _ in self.cols) + ")",
                       [[r.get(k) for k in self.cols] for r in self.rows])

    def write(self, rows):
        book = Workbook()
        book.active.append(self.cols)
        for row in rows:
            book.active.append([row.get(k) for k in self.cols])
        book.save(self.path)
        book.close()

    def test_four_modes(self):
        with patch.object(w, "connect", side_effect=AssertionError), patch.object(w, "initialize", side_effect=AssertionError):
            province = w.run(None, *self.period, source="file", mode="file")
            city = w.run(None, *self.period, source="file", mode="file", city="杭州市")
        self.assertNotEqual(province["output_file"], city["output_file"])
        self.assertNotIn("宁波", Path(city["output_file"]).read_text(encoding="utf8"))
        self.assertEqual(city["quality"]["denominator_orders"], 2)
        self.assertEqual(city["quality"]["numerator_orders"], 1)
        self.assertTrue(all(r["dimension"]["city"] == "杭州市" for r in city["results"]))
        self.assertEqual([r for r in province["results"] if r["dimension"].get("city") == "杭州市"],
                         [r for r in city["results"] if r["dimension_type"] != "city_business_type"])
        with patch.object(w, "connect", return_value=self.db), patch.object(w, "initialize"):
            self.assertEqual(province["results"], w.run(None, *self.period)["results"])
            self.assertEqual(city["results"], w.run(None, *self.period, city="杭州")["results"])
        owners = {r["metric_code"] for r in self.db.execute("SELECT metric_code FROM metric_run")}
        self.assertEqual(owners, {w.METRIC_CODE, w.METRIC_CODE + "_杭州"})

    def test_city_without_counties(self):
        result = w.run(None, *self.period, source="file", city="杭州", mode="file", include_county=False)
        self.assertEqual(result["results"][0]["metric_value"], 0.5)
        self.assertFalse(any(r["dimension_type"] == "province" for r in result["results"]))

    def test_offline_cli(self):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(w.__file__).resolve()), "--month", "2026-11",
             "--city", "杭州", "--source", "file", "--mode", "file"],
            check=True, encoding="utf8", capture_output=True)
        report = json.loads(result.stdout)
        self.assertEqual(report["city"], "杭州")
        self.assertEqual(report["quality"]["file_rows"], 2)
        self.assertTrue(Path(report["output_file"]).exists())

    def test_custom_root_takes_priority(self):
        root = Path.cwd() / "自定义 目录"
        self.path = root / "integration_opening" / self.path.name
        self.path.parent.mkdir(parents=True)
        self.write(self.rows[:1])
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(w.__file__).resolve()), "--month", "2026-11",
             "--city", "杭州", "--source", "file", "--source-dir", str(root), "--mode", "file"],
            check=True, encoding="utf8", capture_output=True)
        report = json.loads(result.stdout)
        self.assertEqual(report["quality"]["file_rows"], 1)
        saved = json.loads(Path(report["output_file"]).read_text(encoding="utf8"))
        self.assertEqual(saved["source_runs"], [str(self.path.resolve())])

    def test_missing_custom_root_does_not_fall_back(self):
        with self.assertRaisesRegex(FileNotFoundError, "指定目录"):
            w.run(None, *self.period, mode="file", source="file", source_dir=Path("指定目录"))

    def test_database_rejects_source_dir(self):
        with patch.object(w, "load_rows", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "--source file"):
                w.run(None, *self.period, source_dir=Path("指定目录"))

    def test_failures(self):
        for city in ["", "上海", "全省", "温州"]:
            with self.assertRaises(ValueError):
                w.run(None, *self.period, source="file", mode="file", city=city)
        self.write(self.rows + [dict(self.rows[0], 工单状态="已撤单")])
        with self.assertRaisesRegex(ValueError, "冲突"):
            w.run(None, *self.period, source="file", mode="file")
        with self.assertRaisesRegex(FileNotFoundError, "fetch_withdrawal_orders"):
            w.run(None, *integration_opening_period("2026-10"), source="file", mode="file")
