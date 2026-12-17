import importlib.util
from pathlib import Path
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from metrics.complaint import after_sales_complaint_metrics as m


def source(order='1', hours=1, **kwargs):
    start = datetime(2026, 9, 1)
    row = {'工单号': order, '派单时间': str(start), '结单时间': str(start + timedelta(hours=hours)),
           '所属地市': '杭州市', '业务类别': '集客->专线专网', '客服流水号': '00001',
           '业务保障等级': '', '完成建议': '用户侧内部线缆'}
    row.update(kwargs)
    return row


class AfterSalesTests(unittest.TestCase):
    def test_fault_address_and_review(self):
        rows = [source(投诉内容="【故障地点】浙江省绍兴市越城区"),
                source("2", 投诉内容="【故障地点】A端:浙江省@杭州市 Z端:浙江省@湖州市"),
                source("3", 投诉内容="【集团名称】宁波市【故障地点】杭州市湖州街")]
        a,b,c = m.calculate(rows,"2026-09")["details"]
        self.assertEqual((a["city"],b["city"],c["city"]),("绍兴","杭州","杭州"))
        self.assertTrue(b["city_review"])
        r = m.calculate(rows,"2026-09",city_reviews={"2":"湖州"})
        self.assertEqual(r["details"][1]["city"],"湖州")
        with self.assertRaises(ValueError):
            m.calculate(rows,"2026-09",city_reviews={"2":"宁波"})

    def test_cross_city_actual_location(self):
        def case(**kw):
            r = source(投诉内容="【故障地点】A端:浙江省@杭州市@上城区@街道 Z端:浙江省@舟山市@普陀区@街道",
                       当前责任班组="舟山网络", 最后处理班组="普陀网络部", **kw)
            d = m.calculate([r], "2026-09")["details"][0]
            return d["city"], d["city_review"]
        self.assertEqual(case(附加说明="故障地址：A端:浙江省@杭州市"), ("杭州", False))
        self.assertEqual(case(附加说明="故障地址：舟山市普陀区"), ("舟山", False))
        self.assertEqual(case(), ("舟山", True))
        self.assertEqual(case(附加说明="故障地址：舟山市", 结单意见="故障地址：杭州市"), ("杭州", True))

    def test_fiber_evidence(self):
        rows = [source(完成建议="传输->光缆"),
                source("2", 完成建议="光功率不达标", 结单意见="皮线光缆受损"),
                source("3", 完成建议="光功率不达标", 结单意见="排除光缆故障"),
                source("4", 完成建议="非集团客户", 附加报结信息="光缆故障")]
        self.assertEqual([x["reason_category"] for x in m.calculate(rows,"2026-09")["details"]],
                         ["光缆故障","光缆故障","未匹配","非集客业务"])

    def test_exact_sla_boundary_and_unrounded_excess(self):
        for level, limit in m.SLA_HOURS.items():
            with self.subTest(level=level):
                report = m.calculate([source(hours=limit, 业务保障等级=level),
                                      source('2', limit + 1/3600, 业务保障等级=level)], '2026-09')
                self.assertFalse(report['details'][0]['sla_exceeded'])
                self.assertTrue(report['details'][1]['sla_exceeded'])
                self.assertEqual(report['province']['sla_exceeded_count'], 1)

    def test_missing_and_reverse_time_not_zero_filled(self):
        r = m.calculate([source(), source('2', 结单时间=None), source('3', -1)], '2026-09')
        self.assertEqual(r['province']['complaint_count'], 2)
        self.assertEqual(r['details'][1]['exclusion_reason'], '结单时间为空')
        self.assertTrue(r['details'][2]['in_scope'])
        self.assertEqual(r['province']['valid_duration_count'], 1)
        self.assertEqual(r['province']['average_hours'], 1)

    def test_blank_closing_time_excluded_before_aggregation(self):
        rows = [source(str(i), 结单时间=t) for i, t in enumerate((None, '', '  ', '格式异常'))]
        r = m.calculate(rows, '2026-09')
        self.assertEqual(r['quality']['结单时间为空'], 3)
        self.assertEqual(r['province']['complaint_count'], 1)
        self.assertEqual(sum(c['complaint_count'] for c in r['cities']), 1)
        self.assertEqual(r['quality']['原因样本'], 1)

    def test_weighted_province_and_source_time_mapping(self):
        r = m.calculate([source(hours=1), source('2', 3), source('3', 8, 所属地市='宁波')], '2026-09')
        self.assertEqual(r['province']['average_hours'], 4)
        self.assertEqual(r['details'][0]['entry_time'], '2026-09-01 00:00:00')

    def test_scope_and_month_boundaries(self):
        rows = [source(), source('2', 客服流水号='/'), source('3', 业务类别='千里眼'),
                source('4', 所属地市='郑州市'), source('5', 派单时间='2026-10-01 00:00:00'),
                source('6', 派单时间='2026-09-30 23:59:59', 结单时间='2026-10-01 01:00:00')]
        r = m.calculate(rows, '2026-09')
        self.assertEqual(r['province']['complaint_count'], 2)
        self.assertEqual(sum(x['complaint_count'] for x in r['cities']), 2)

    def test_unknown_level_audited_and_zero_duration_valid(self):
        r = m.calculate([source(hours=0, 业务保障等级='特级')], '2026-09')
        self.assertEqual(r['province']['average_hours'], 0)
        self.assertEqual(r['province']['sla_evaluated_count'], 0)
        self.assertEqual(r['quality']['未知保障等级'], 1)

    def test_duration_uses_closing_time_not_last_processing_time(self):
        r = m.calculate([source(hours=1, 最后处理时间='2026-09-02 00:00:00')], '2026-09')
        self.assertEqual(r['province']['average_hours'], 1)
        self.assertEqual(r['details'][0]['closing_time'], '2026-09-01 01:00:00')

    def test_customer_serial_filter_before_business_keyword(self):
        rows = [source(客服流水号='   ', 业务类别='千里眼'),
                source('2', 业务类别='集客->专线专网->互联网专线'),
                source('3', 业务类别='专线专网'),
                source('4', 业务类别='互联网专线')]
        r = m.calculate(rows, '2026-09')
        self.assertEqual(r['details'][0]['exclusion_reason'], '客服流水号为空，自建工单')
        self.assertEqual(r['province']['complaint_count'], 2)
        self.assertEqual(r['quality']['客服流水号为空，自建工单'], 1)
        self.assertEqual(r['quality']['不属于专线专网'], 1)

    def test_reason_priority_unknown_and_empty(self):
        r = m.calculate([source(完成建议='用户侧设备故障'), source('2', 完成建议='无法判断'), source('3', 完成建议='/')], '2026-09')
        self.assertEqual(r['details'][0]['reason_category'], '用户侧设备')
        self.assertEqual(r['details'][0]['matched_categories'], ['用户侧设备', '设备故障'])
        self.assertEqual(r['quality']['原因样本'], 2)
        self.assertEqual(r['quality']['原因未匹配'], 1)

    def test_fiber_paths_and_customer_cable_priority(self):
        for value in ['PON->外线光缆', '传输->光缆->中断', '传输->光缆->受损']:
            self.assertEqual(m.classify_reason(value)[0], '光缆故障')
        self.assertEqual(m.classify_reason('用户侧内部线缆->光纤故障')[0], '用户侧内部线缆')

    def test_no_data_is_null_and_duplicate_rejected(self):
        self.assertIsNone(m.calculate([], '2026-09')['province']['average_hours'])
        with self.assertRaises(ValueError):
            m.calculate([source(), source()], '2026-09')

    def test_result_integrity_and_reconciliation(self):
        r = m.calculate([source(), source('2', 9, 所属地市='宁波市')], '2026-09')
        self.assertEqual(sum(x['total_duration_hours'] for x in r['cities']), r['province']['total_duration_hours'])
        keys = [(x['metric_code'], x['dimension_type'], str(x['dimension'])) for x in r['results']]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(r['city_levels']), 44)

    def test_file_output_has_audit_sheets(self):
        import tempfile
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'report.xlsx'
            m.export_excel(m.calculate([source()], '2026-09'), file)
            book = load_workbook(file, read_only=True)
            self.assertEqual(len(book.sheetnames), 7)
            self.assertIn('逐单计算明细', book.sheetnames)
            self.assertEqual(next(book['全省地市汇总'].values)[0], '地市')
            book.close()

    def test_template_extensions_are_case_insensitive(self):
        from reporting.build_internet_line_ppt import _merge_template_content_types
        from xml.etree import ElementTree as ET
        ns = 'http://schemas.openxmlformats.org/package/2006/content-types'
        source_xml = f'<Types xmlns="{ns}"><Default Extension="jpg" ContentType="image/jpeg"/></Types>'
        template_xml = f'<Types xmlns="{ns}"><Default Extension="JPG" ContentType="image/.jpg"/></Types>'
        root = ET.fromstring(_merge_template_content_types(source_xml, template_xml))
        defaults = root.findall(f'{{{ns}}}Default')
        self.assertEqual(len(defaults), 1)
        self.assertEqual(defaults[0].get('ContentType'), 'image/jpeg')


if __name__ == '__main__':
    unittest.main()
