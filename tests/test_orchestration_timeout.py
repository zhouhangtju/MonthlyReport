import sqlite3
import unittest
from collections import Counter

from metrics.opening.timeout_intermediate import RAW, FIELDS, TABLE, columns, clean
from metrics.opening.timeout_metrics import calculate, bounds
from storage.metric_results import read_results


class TimeoutTests(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript(f"""
        CREATE TABLE orch_opening ({columns(RAW)});
        CREATE TABLE {TABLE} (metric_run_id,{columns(FIELDS)});
        CREATE TABLE metric_run(metric_run_id,metric_code,metric_version,period_start,
            period_end,started_at,status,source_runs,finished_at);
        CREATE TABLE result_orchestration_timeout(result_id INTEGER PRIMARY KEY,
            metric_run_id,metric_code,dimension_type,dimension_value,numerator,denominator,metric_value);
        CREATE TABLE data_retention_purge(dataset_code,purged_at,period_start,period_end);
        CREATE TABLE etl_run(run_id,dataset_code,status,rows_failed,period_start,period_end,started_at);
        INSERT INTO etl_run VALUES ('a','orch_opening','success',0,'2026-11-01','2026-11-30','2026-12-01');
        """)
        self.base = dict.fromkeys(RAW)
        self.base.update(业务分类="集客专线（省内）", 地市="杭州市", 订单类型="开通",
                         订单结束时间="2026-11-01", 订单状态="已完成", 是否超时="是", 是否撤单重录="否")

    def add(self, number, **kwargs):
        row = dict(self.base, 订单号=str(number), **kwargs)
        self.db.execute("INSERT INTO orch_opening VALUES (" + ",".join("?" for _ in RAW) + ")",
                        [row[k] for k in RAW])

    def test_filters(self):
        for key, values in {"业务分类": ["省际"], "业务类型": ["E企组网", "专线卫士", "行业视频专线版"],
                            "主题": ["割接测试1", "a端到端", "测试"], "订单类型": ["拆除"]}.items():
            for value in values:
                self.assertIsNone(clean({**self.base, key: value}, Counter()))
        for status in ("已撤单", "已驳回"):
            row = clean(dict(self.base, 订单状态=status), Counter())
            self.assertEqual((row["订单状态-2"], row["是否超时-2"], row["是否超时"]), ("撤退单", "否", "是"))

    def test_pipeline(self):
        self.add(1, 订单状态="已关闭")
        self.add(2, 订单状态="已驳回", 是否撤单重录="是")
        self.add(3, 订单类型="变更", 地市="宁波", 订单结束时间="2026-11-30 23:59:59")
        self.add(4, 订单结束时间="2026-12-01")
        self.add(5, 主题="端到端")
        report = calculate(self.db, "2026-11")
        rows = read_results(self.db, "orchestration_timeout_metrics", report["metric_run_id"])
        self.assertEqual(len(rows), 216)
        self.assertEqual(len({(r["dimension_value"], r["metric_code"]) for r in rows}), 216)
        self.assertEqual([r["metric_value"] for r in rows[:6]], [3, 2, 2/3, 2, None, None])
        self.assertEqual(rows[26]["metric_value"], .5)
        self.assertIsNone(rows[-4]["metric_value"])
        second = calculate(self.db, "2026-11", True)
        self.assertNotEqual(second["metric_run_id"], report["metric_run_id"])
        self.assertEqual(read_results(self.db, "orchestration_timeout_metrics",
                                      second["metric_run_id"])[5]["metric_value"], 1)

    def test_city_prefix(self):
        self.add(1, 地市="浙江湖州市")
        report = calculate(self.db, "2026-11")
        self.assertEqual(report["audit"]["未归属地市（仅计全省）"], 0)

    def test_unknown(self):
        self.add(1, 地市=None, 是否超时=None)
        report = calculate(self.db, "2026-11")
        self.assertEqual(report["audit"]["未归属地市（仅计全省）"], 1)
        self.assertIsNone(self.db.execute("SELECT metric_value FROM result_orchestration_timeout "
                                          "WHERE metric_code='timeout_rate'").fetchone()[0])

    def test_missing(self):
        self.assertEqual(bounds("2024-02")[1], "2024-02-29")
        with self.assertRaisesRegex(ValueError, "未覆盖"):
            calculate(self.db, "2026-12")
        with self.assertRaisesRegex(ValueError, "没有符合"):
            with self.db:
                calculate(self.db, "2026-11")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM metric_run").fetchone()[0], 0)
