from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook

from metrics.complaint import repeat_rate as r


def ticket(order, day, **kw):
    item = dict(工单号=order, 派单时间=f"2026-11-{day:02d} 09:00:00", 业务类别="专线专网",
                计费号码="E551", 手机号码="", 客服流水号=order, 工单状态="正常结束",
                所属地市="杭州市", 工单主题="网络故障", 退单原因="", 最后处理班组="",
                投诉内容="【故障地点】A端:杭州市 Z端:宁波市", 结单意见="")
    item.update(kw)
    return item


class LinePeriodTests(TestCase):
    def test_cross_city_and_manual_review(self):
        rows = [ticket("1", 1, 结单意见="实际故障地址：宁波市江北区"), ticket("2", 2)]
        full = r.calculate(rows, "2026-11-01", "2026-11-02", r.LINE)
        self.assertEqual(full["quality"]["city_corrected_rows"], 1)
        self.assertEqual(full["quality"]["city_review_rows"], 1)
        for item in full["results"][1:]:
            city = item["dimension"]["city"]
            single = r.calculate(rows, "2026-11-01", "2026-11-02", r.LINE, selected_city=city)
            self.assertEqual(single["results"], [item])
            self.assertEqual(item["numerator"], 1)
            self.assertEqual(len(single["details"]["numerator"]), 1)
            self.assertTrue(all(x["_resolved_city"] == city for v in single["details"].values() for x in v))
        reviewed = r.calculate(rows, "2026-11-01", "2026-11-02", r.LINE, city_reviews={"2":"宁波"})
        self.assertEqual(reviewed["quality"]["city_review_rows"], 0)
        self.assertEqual(reviewed["results"][1]["dimension"]["city"], "宁波")

    def test_month_and_files(self):
        self.assertEqual(r.monthly_period("2027-01"), ("2026-11-01", "2027-01-31"))
        with TemporaryDirectory() as tmp, patch.object(r, "connect", side_effect=AssertionError):
            folder = Path(tmp)/"eoms_complaint"
            folder.mkdir()
            opts = dict(source="file", source_dir=tmp, mode="file", output=Path(tmp)/"test.json")
            for part, day in [("20260901-20261101", 1), ("20261102-20261130", 2)]:
                row = ticket(str(day), day)
                wb = Workbook()
                wb.active.append(list(row))
                wb.active.append(list(row.values()))
                wb.save(folder/f"投诉工单_原始数据_{part}.xlsx")
            a = r.run_line(month="2026-11", **opts)
            b = r.run_line(start_date="2026-09-01", end_date="2026-11-30", **opts)
            self.assertEqual(a["metric_code"], b["metric_code"])
            self.assertEqual(a["metric_code"], r.LINE.metric_code)
            self.assertEqual(a["results"][0]["numerator"], 1)
            c = r.run_line(start_date="2026-11-01", end_date="2026-11-02", city="杭州市", **opts)
            self.assertEqual(c["metric_code"], r.LINE.metric_code+"_custom_杭州")
            self.assertEqual(c["results"], a["results"][1:])
            with self.assertRaises(FileNotFoundError):
                r.run_line(month="2026-12", **opts)

    def test_invalid_options(self):
        for opts in [dict(month="2026-11",start_date="2026-11-01"), dict(start_date="2026-11-01"),
                     dict(month="2026-11",source_dir="tmp"), dict(month="2026-11",city="南京")]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                r.run_line(**opts)

    def test_camera_unchanged(self):
        rows = [ticket("1", 1, 业务类别="千里眼", 投诉内容="【故障地点】绍兴市越城区")]
        a = r.calculate(rows, "2026-11-01", "2026-11-02", r.QLY)
        self.assertEqual(a["results"][1]["dimension"]["city"], "杭州")
        self.assertNotIn("city_review_rows", a["quality"])
