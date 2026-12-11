import unittest
from unittest.mock import MagicMock, patch
from copy import deepcopy
from metrics.complaint import after_sales_complaint_metrics as m


def report():
    return dict(report_month='2026-11', cities=[dict(city=c,complaint_count=1) for c in m.CITIES], province=dict(complaint_count=11))


def baseline():
    return dict(month='2026-10',cities={c:dict(stock=100,products={'互联网专线':100}) for c in m.CITIES})


def order(n='1', **values):
    r={'订单号':n,'订单结束时间':'2026-11-30 23:59:59','订单状态':'已完成','业务分类':'集客专线（省内）',
       '业务类型':'互联网专线','订单类型':'开通','地市':'杭州市','区县名称':'上城区'}
    r.update(values)
    return r


class RatioTests(unittest.TestCase):
    def test_rollforward_and_weighted_province(self):
        r=m.calculate_ratio(report(),[order(),order('2',订单类型='拆除'),order('3')],baseline(),{})
        self.assertEqual(r['province']['closing_stock'],1101)
        self.assertAlmostEqual(r['province']['complaints_per_10000'],11/1101*10000)
        self.assertEqual(r['cities'][0]['closing_stock'],101)
        self.assertEqual(len(r['results']),60)

    def test_scope_time_and_exclusions(self):
        rows=[order(),order('2',订单结束时间='2026-12-01 00:00:00'),order('3',订单状态='在途'),
              order('4',业务分类='集客专线（省际）'),order('5',订单类型='变更')]
        for i,b in enumerate(('E企组网','e企组网','专线卫士','专线卫视','行业视频专线版','智能组网网络'),6):
            rows.append(order(str(i),业务类型=b))
        r=m.calculate_ratio(report(),rows,baseline(),{})
        self.assertEqual(r['province']['openings'],1)

    def test_mv_remains_and_normalized_business(self):
        r=m.calculate_ratio(report(),[order(业务类型='行业视频MV专线'),order('2',业务分类='集客专线(省内)')],baseline(),{})
        self.assertEqual(r['province']['openings'],2)
        self.assertEqual(r['closing_stock']['cities']['杭州']['products']['视频监控'],1)

    def test_county_city_correction(self):
        rows=[order(地市='温岭市',区县名称='温岭市')]
        r=m.calculate_ratio(report(),rows,baseline(),{'温岭市':{'台州'},'温岭':{'台州'}})
        self.assertEqual(r['corrections'][0]['city'],'台州')
        self.assertEqual(next(x for x in r['cities'] if x['city']=='台州')['openings'],1)

    def test_unknown_ambiguous_and_conflicting_city_block(self):
        for city,county,aliases in [('郑州市','',{}),('高新区','',{'高新区':{'杭州','宁波'}}),
                                     ('温岭市','上城区',{'温岭市':{'台州'},'上城区':{'杭州'}})]:
            with self.subTest(city=city),self.assertRaises(ValueError):
                m.calculate_ratio(report(),[order(地市=city,区县名称=county)],baseline(),aliases)

    def test_duplicate_order_blocks(self):
        with self.assertRaises(ValueError):m.calculate_ratio(report(),[order(),order()],baseline(),{})

    def test_zero_stock_undefined(self):
        b=baseline();b['cities']['杭州']=dict(stock=0,products={'互联网专线':0})
        r=m.calculate_ratio(report(),[],b,{})
        self.assertIsNone(r['cities'][0]['complaints_per_10000'])

    def test_missing_city_and_wrong_month_block(self):
        b=baseline();del b['cities']['舟山']
        with self.assertRaises(ValueError):m.calculate_ratio(report(),[],b,{})
        b=baseline();b['month']='2026-09'
        with self.assertRaises(ValueError):m.calculate_ratio(report(),[],b,{})

    def test_negative_stock_block_and_inputs_unchanged(self):
        b=baseline();before=deepcopy(b)
        m.calculate_ratio(report(),[order()],b,{})
        self.assertEqual(b,before)
        b['cities']['杭州']=dict(stock=0,products={'互联网专线':0})
        with self.assertRaises(ValueError):m.calculate_ratio(report(),[order(订单类型='拆除')],b,{})

    def test_previous_month_year_boundary(self):
        self.assertEqual(m.previous_month('2026-01'),'2025-12')

    def test_smart_network_excluded_from_baseline_and_movements(self):
        b=baseline();b['cities']['杭州']=dict(stock=150,products={'互联网专线':100,'智能组网网络':50})
        original=deepcopy(b)
        rows=[order(业务类型='智能组网网络'),order('2',业务类型='智能组网网络',订单类型='拆除')]
        result=m.calculate_ratio(report(),rows,b,{})
        self.assertEqual(result['cities'][0]['previous_stock'],100)
        self.assertEqual(result['cities'][0]['closing_stock'],100)
        self.assertEqual(result['cities'][0]['openings'],0)
        self.assertEqual(result['cities'][0]['removals'],0)
        self.assertNotIn('智能组网网络',result['closing_stock']['cities']['杭州']['products'])
        self.assertEqual(result['baseline']['excluded_product_records'][0]['quantity'],50)
        self.assertEqual(b,original)
        self.assertTrue(all(not r['included'] for r in result['details']))
        b['cities']['杭州']=dict(stock=50,products={'智能组网网络':50})
        result=m.calculate_ratio(report(),[],b,{})
        self.assertEqual(result['cities'][0]['closing_stock'],0)
        self.assertIsNone(result['cities'][0]['complaints_per_10000'])

    def test_partial_month_coverage_blocks_before_reading_rows(self):
        conn=MagicMock()
        conn.execute.return_value.fetchall.return_value=[dict(run_id='partial',period_start='2026-11-01',period_end='2026-11-15')]
        with patch.object(m,'connect') as connect:
            connect.return_value.__enter__.return_value=conn
            with self.assertRaisesRegex(ValueError,'完整月份'):
                m.load_movements('2026-11')

    def test_ratio_export_preserves_existing_sheets(self):
        import tempfile
        from pathlib import Path
        from openpyxl import load_workbook
        from metrics.complaint import after_sales_complaint_metrics as metrics
        full=metrics.calculate([], '2026-11')
        full['complaint_ratio']=m.calculate_ratio(full,[order()],baseline(),{})
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'report.xlsx'
            metrics.export_excel(full,path)
            wb=load_workbook(path,read_only=True,data_only=True)
            self.assertEqual(len(wb.sheetnames),10)
            self.assertIn('万投比及存量递推',wb.sheetnames)
            values=list(wb['万投比及存量递推'].values)
            self.assertEqual(len(values),13)
            self.assertIn('万投比（起/万条）',values[0])
            wb.close()


if __name__=='__main__':unittest.main()
