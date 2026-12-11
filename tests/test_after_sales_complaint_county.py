from copy import deepcopy
import unittest
from metrics.complaint import after_sales_complaint_metrics as c


def mapping():
    return c.CountyMap([('杭州','上城区','上城'),('杭州','钱塘区','钱塘'),('嘉兴','南湖区','嘉禾'),('嘉兴','秀洲区','嘉禾')])


def data():
    baseline=[dict(county='上城',products={'互联网专线':100,'智能组网网络':20}),
              dict(county='钱塘',products={'互联网专线':200}),dict(county='嘉禾',products={'互联网专线':300})]
    report=dict(report_month='2026-11',details=[dict(order_id='e1',city='杭州',in_scope=True)])
    ratio=dict(baseline=dict(county_source_rows=baseline),details=[],results=[],closing_stock={},cities=[
        dict(city='杭州',previous_stock=300,openings=0,removals=0,closing_stock=300,complaint_count=1),
        dict(city='嘉兴',previous_stock=300,openings=0,removals=0,closing_stock=300,complaint_count=0)])
    complaints=[{'工单号':'e1','所属区县':'上城区'}]
    return report,ratio,complaints


class CountyTests(unittest.TestCase):
    def test_standard_alias_merge_and_historical_suffixes(self):
        m=mapping()
        self.assertEqual(m.resolve('嘉兴','南湖区')[0],('嘉兴','嘉禾'))
        self.assertEqual(m.resolve('嘉兴','秀洲区')[0],('嘉兴','嘉禾'))
        self.assertEqual(m.resolve('杭州','钱塘新区')[0],('杭州','钱塘'))
        old=c.CountyMap([('台州','玉环市','玉环'),('杭州','临安区','临安')])
        self.assertEqual(old.resolve('台州','玉环县')[0],('台州','玉环'))
        self.assertEqual(old.resolve('杭州','临安市')[0],('杭州','临安'))

    def test_city_boundary_and_ambiguity(self):
        m=mapping()
        self.assertIsNone(m.resolve('嘉兴','上城区')[0])
        self.assertIsNone(m.resolve('杭州',None,(('主题','上城钱塘均涉及',True),))[0])
        self.assertEqual(m.resolve('杭州',None,(('主题','浙江省杭州市钱塘_项目',True),))[0],('杭州','钱塘'))

    def test_duplicate_baseline_aliases_aggregate(self):
        raw=data()[1]['baseline']['county_source_rows']
        raw[-1]=dict(county='南湖区',products={'互联网专线':100})
        raw.append(dict(county='秀洲区',products={'互联网专线':200}))
        stock,audit=c.normalize_baseline(raw,mapping())
        self.assertEqual(stock['嘉兴|嘉禾']['stock'],300)
        self.assertEqual(audit,[])
        self.assertNotIn('智能组网网络',stock['杭州|上城']['products'])

    def test_missing_baseline_blocks(self):
        with self.assertRaisesRegex(ValueError,'基数缺失'):
            c.normalize_baseline(data()[1]['baseline']['county_source_rows'][:-1],mapping())

    def test_unknown_baseline_audited(self):
        raw=data()[1]['baseline']['county_source_rows']
        raw.append(dict(county='省级',products={'互联网专线':10}))
        stock,audit=c.normalize_baseline(raw,mapping())
        self.assertEqual(sum(x['stock'] for x in stock.values()),600)
        self.assertEqual(audit[0]['stock'],10)

    def test_rollforward_and_result_count(self):
        report,ratio,complaints=data()
        ratio['details']=[dict(order_id='o1',city='杭州',included=True)]
        orders=[{'订单号':'o1','地市':'杭州市','区县名称':'上城区','订单类型':'开通','业务类型':'互联网专线'}]
        before=deepcopy(ratio['baseline'])
        c.calculate_counties(report,ratio,complaints,orders,mapping())
        row=ratio['closing_stock']['counties']['杭州|上城']
        self.assertEqual(row['stock'],101)
        self.assertEqual(ratio['counties'][1]['county'],'上城')
        actual=next(x for x in ratio['counties'] if x['county']=='上城')
        self.assertAlmostEqual(actual['complaints_per_10000'],1/101*10000)
        self.assertEqual(len(ratio['results']),18)
        self.assertEqual(ratio['baseline'],before)

    def test_unmatched_not_distributed(self):
        report,ratio,complaints=data();complaints[0]['所属区县']=None
        c.calculate_counties(report,ratio,complaints,[],mapping())
        self.assertEqual(sum(x['complaint_count'] for x in ratio['counties']),0)
        self.assertEqual(len(ratio['county_unmatched_complaints']),1)
        self.assertFalse(ratio['county_quality']['complaint_scope_complete'])
        self.assertEqual(ratio['cities'][0]['complaint_count'],1)

    def test_complaints_use_eligible_scope_only(self):
        report,ratio,complaints=data()
        report['details'].append(dict(order_id='e2',city='杭州',in_scope=False))
        complaints.append({'工单号':'e2','所属区县':'上城区'})
        c.calculate_counties(report,ratio,complaints,[],mapping())
        self.assertEqual(ratio['county_quality']['matched_complaints'],1)

    def test_zero_denominator_is_none(self):
        report,ratio,complaints=data()
        ratio['baseline']['county_source_rows'][0]['products']={'互联网专线':0}
        c.calculate_counties(report,ratio,complaints,[],mapping())
        actual=next(x for x in ratio['counties'] if x['county']=='上城')
        self.assertIsNone(actual['complaints_per_10000'])

    def test_compare_county_and_product(self):
        report,ratio,complaints=data()
        raw=deepcopy(ratio['baseline']['county_source_rows'])
        c.calculate_counties(report,ratio,complaints,[],mapping())
        c.compare_counties(ratio,raw,mapping())
        self.assertEqual(ratio['county_manual_comparison']['differences'],[])
        raw[0]['products']['互联网专线']=99
        c.compare_counties(ratio,raw,mapping())
        self.assertEqual(ratio['county_manual_comparison']['differences'][0]['difference'],1)

    def test_previous_database_counties_can_continue(self):
        report,ratio,complaints=data()
        c.calculate_counties(report,ratio,complaints,[],mapping())
        closing=deepcopy(ratio['closing_stock'])
        next_report,next_ratio,next_complaints=data();next_ratio['baseline']=closing
        c.calculate_counties(next_report,next_ratio,next_complaints,[],mapping())
        self.assertEqual(sum(x['closing_stock'] for x in next_ratio['counties']),600)


if __name__=='__main__':unittest.main()
