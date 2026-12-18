import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from metrics.complaint import after_sales_complaint_metrics as m
from metrics.complaint.after_sales_sources import file_rows


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    book.active.append(list(rows[0]))
    for row in rows:
        book.active.append(list(row.values()))
    book.save(path)


class PeriodTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.options = dict(source='file', source_dir=self.root, mode='file', output_dir=self.root)
        self.dates = dict(start_date='2026-10-31', end_date='2026-11-01')
        row = dict(工单号='1', 派单时间='2026-10-31 00:00:00', 结单时间='2026-10-31 01:00:00',
                   所属地市='宁波市', 业务类别='专线专网', 客服流水号='s1', 业务保障等级='AAA',
                   完成建议='用户侧设备', 投诉内容='【故障地点】杭州市上城区')
        self.rows = [row, dict(row, 工单号='2', 所属地市='杭州', 投诉内容='【故障地点】宁波市江北区',
                               派单时间='2026-11-01 23:59:59', 结单时间='2026-11-02 02:00:00'),
                     dict(row, 工单号='3', 结单时间='', 所属地市='杭州')]
        write_rows(self.root/'eoms_complaint/投诉工单_原始数据_20261001-20261130.xlsx', self.rows)

    def test_custom_source_and_city(self):
        with patch.object(m, 'connect', side_effect=AssertionError), patch.object(m, 'attach_ratio', side_effect=AssertionError):
            city = m.run(**self.dates, **self.options, city='杭州市')
            province = m.run(**self.dates, **self.options)
            full = m.run(**self.options, start_date='2026-11-01', end_date='2026-11-30')
        self.assertEqual(full['province']['complaint_count'], 1)
        self.assertIsNone(full['complaint_ratio'])
        self.assertEqual(province['province']['complaint_count'], 2)
        self.assertEqual(city['cities'][0]['complaint_count'], 1)
        self.assertEqual(city['reason_top5'][0]['count'], 1)
        self.assertEqual(city['quality']['结单时间为空'], 1)
        self.assertEqual(city['metric_code'], m.OWNER+'_custom_杭州')
        self.assertIsNone(city['province'])
        self.assertTrue(all(r['dimension'].get('city')=='杭州' for r in city['results']))
        self.assertFalse(any(r['metric_code'].startswith('line_stock_') for r in city['results']))
        ratios = [r for r in city['results'] if r['metric_code']=='complaints_per_10000']
        self.assertTrue(ratios)
        self.assertTrue(all(r['metric_value'] is None and r['denominator'] is None for r in ratios))
        self.assertNotEqual(province['output_file'], city['output_file'])
        with patch.object(m,'load_sources',return_value=(self.rows,['run'])):
            db = m.run(**self.dates, city='杭州', mode='file', output_dir=self.root)
        self.assertEqual(db['results'], city['results'])

    def test_month_city_local_chunks(self):
        folder = self.root/'orch_opening'
        row = dict(订单号='1', 订单结束时间='2026-11-01 00:00:00', 订单状态='已完成',
                   业务分类='集客专线（省内）', 业务类型='互联网专线', 订单类型='开通', 地市='杭州', 区县名称='上城区')
        write_rows(folder/'专线工单_2026-11-01_2026-11-03.xlsx', [row])
        with self.assertRaisesRegex(FileNotFoundError,'2026-11-04'):
            file_rows('orch_opening','2026-11-01','2026-11-30',self.root)
        write_rows(folder/'专线工单_2026-11-04_2026-11-30.xlsx',
                   [dict(row, 订单号='2', 订单结束时间='2026-11-05', 地市='宁波')])
        baseline = dict(month='2026-10', cities={c:dict(stock=10,products={'互联网专线':10}) for c in m.CITIES},
                        county_source_rows=[dict(city=c, county=c+'区', products={'互联网专线':10}) for c in m.CITIES])
        mapping = m.CountyMap((c,'上城区' if c=='杭州' else c+'区',c+'区') for c in m.CITIES)
        with patch.object(m,'load_previous_stock',return_value=baseline), patch.object(m.CountyMap,'from_file',return_value=mapping):
            report = m.run('2026-11',city='杭州',**self.options)
        self.assertEqual(len(report['source_runs']),3)
        self.assertEqual(report['metric_code'], m.OWNER+'_杭州')
        self.assertEqual(report['complaint_ratio']['cities'][0]['closing_stock'],11)
        self.assertEqual(set(report['complaint_ratio']['baseline']['cities']),{'杭州'})
        city, county = m.prepare_stock_tables(report)
        self.assertEqual([r['地区'] for r in city],['杭州'])
        self.assertEqual([r['地市'] for r in county],['杭州'])

    def test_invalid_args(self):
        for options in [{}, dict(start_date='2026-11-01'), dict(month='2026-11',**self.dates),
                        dict(month='2026-11',source_dir=self.root), dict(city='南京',**self.dates),
                        dict(start_date='2026-11-02',end_date='2026-11-01'),
                        dict(line_stock_baseline='x.xlsx',**self.dates)]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                m.run(**options)
