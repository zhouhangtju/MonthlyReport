"""Offline regression tests for county comparisons through provincial batches."""
import json
import unittest
from collections import Counter
from unittest.mock import patch, MagicMock

from metrics.opening import dedicated_line_metrics as dev
from metrics.opening.bycity import city_results as cr
from reporting.export_internet_product_comparisons import comparison_rows


class CountyComparisonsTest(unittest.TestCase):
    def compute(self, missing=False):
        mapping = {"standards": {"杭州": ["上城", "临平"]},
                   "aliases": {"杭州": {"上城": "上城", "临平": "临平"}}, "sha256": "test"}
        with patch.object(cr.citydev, "load_county_mapping", return_value=mapping):
            volumes = cr.CityVolumes("2026-10", ["杭州市"])
        months = []
        for month, count in [("2025-10", 2), ("2026-09", 4), ("2026-10", 6)]:
            if missing and month == "2025-10":
                months.append((month, [[]]))
                continue
            rows = []
            for i in range(count):
                rows.append(dict.fromkeys(dev.READ_COLUMNS, ""))
                rows[-1].update({"订单号": str(i), "订单结束时间": month+"-10 00:00:00",
                                "订单状态": "已完成", "业务类型": "互联网专线",
                                "订单类型": "开通", "产品名称": "互联网专线套餐",
                                "地市": "杭州市", "区县名称": "上城"})
            # Duplicate crossing batch boundaries must not increase any count.
            months.append((month, [rows[:1], rows]))
        dev.calculate_month_batches(months, "2026-10", "2026-10", city_volumes=volumes)
        volumes.complete([], {"2025-10", "2026-09", "2026-10"})
        return volumes

    def get(self, volumes, suffix, county="上城", product="互联网专线套餐"):
        return next(r for r in volumes.by_city["杭州市"]
                    if r["metric_code"] == "internet_product_opening_"+suffix
                    and r["dimension"].get("county") == county
                    and r["dimension"].get("product") == product)

    def test_county_and_city_formulas(self):
        v = self.compute()
        self.assertEqual(self.get(v, "mom")["metric_value"], .5)
        self.assertEqual(self.get(v, "yoy")["metric_value"], 2)
        self.assertEqual(self.get(v, "mom", county=None)["metric_value"], .5)
        for month, expected in [("2025-10", 2), ("2026-09", 4), ("2026-10", 6)]:
            records = [r for r in v.by_city["杭州市"] if r["metric_code"]=="internet_opening_orders"
                       and r["dimension"].get("month")==month]
            city = next(r for r in records if r["dimension_type"]=="month_city")
            counties = [r for r in records if r["dimension_type"]=="month_city_county"]
            self.assertEqual(city["numerator"], expected)
            self.assertEqual(sum(r["numerator"] for r in counties), expected)

    def test_zero_and_missing_are_distinct(self):
        v = self.compute()
        zero = self.get(v, "mom", county="临平")
        self.assertEqual(zero["denominator"], 0)
        self.assertIsNone(zero["metric_value"])
        self.assertEqual(zero["dimension"]["calculation_status"], "基期为零")
        missing = self.get(self.compute(missing=True), "yoy")
        self.assertIsNone(missing["denominator"])
        self.assertEqual(missing["dimension"]["missing_months"], ["2025-10"])

    def test_zero_current_and_unknown_county(self):
        result = cr.citydev.result
        rows = [result("internet_opening_orders", "month_city_county_product",
                       dict(city="杭州市", county="未归属区县", product="互联网专线套餐", month=m), n)
                for m,n in [("2026-10",0),("2026-09",3),("2025-10",2)]]
        cr.citydev.add_comparisons(rows,"杭州市","2026-10")
        comparison = next(r for r in rows if r["metric_code"]=="internet_product_opening_mom"
                          and r["dimension"].get("county")=="未归属区县"
                          and r["dimension"].get("product")=="互联网专线套餐")
        self.assertEqual(comparison["metric_value"], -1)

    def test_all_products_and_publish_export(self):
        v=self.compute()
        comparisons=[r for r in v.by_city["杭州市"] if
                     r["dimension_type"]=="month_city_county_product_comparison"]
        self.assertEqual(len(comparisons), 3*6*2)
        connection=MagicMock()
        connection.execute.return_value.fetchall.return_value=[{"build_id":"test"}]
        with patch.object(cr,"connect") as connect, patch.object(cr,"city_automation",return_value=[]):
            connect.return_value.__enter__.return_value=connection
            cr.publish(None,v,{"build_id":"test"},"province",[],"2026-10",{})
        saved=[row for call in connection.executemany.call_args_list for row in call.args[1]]
        self.assertTrue(any(row[6]=="month_city_county_product_comparison" for row in saved))
        r=self.get(v,"mom")
        record=dict(city="杭州市",county="上城",dimension_value=json.dumps(r["dimension"]),
                    metric_code=r["metric_code"],numerator=r["numerator"],
                    denominator=r["denominator"],metric_value=r["metric_value"])
        exported=comparison_rows([record])[0]
        self.assertEqual(exported["变化率（小数）"], .5)
        self.assertEqual(exported["对比月份"],"2026-09")


if __name__ == "__main__":
    unittest.main()
