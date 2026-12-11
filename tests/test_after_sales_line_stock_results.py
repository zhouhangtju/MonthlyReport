import unittest
from copy import deepcopy
from metrics.complaint import after_sales_complaint_metrics as m


def ratio_fixture():
    key='杭州|上城'
    cities={c:dict(stock=0,products={}) for c in m.CITY_ORDER}
    cities['杭州']=dict(stock=12,products={'视频监控':10,'语音专线-融合云pbx':2})
    ratio=dict(baseline=dict(county_source_rows=[dict(county='上城区',source_row=3,
                    products={'视频监控':6,'行业视频MV专线':3,'语音专线-融合云PBX':2})]),
       county_baseline={key:dict(city='杭州',county='上城',source_rows=[dict(original_county='上城区',row=3)])},
       closing_stock=dict(cities=cities,counties={key:dict(city='杭州',county='上城',stock=12,
                     products={'视频监控':10,'语音专线-融合云pbx':2})}),
       county_movement_audit=[dict(city='杭州',county='上城',business='行业视频MV专线',order_type='开通')],
       counties=[dict(city='杭州',county='上城',quality_status='待核对')],province=dict(closing_stock=12))
    return dict(complaint_ratio=ratio)


class StockDatabaseTests(unittest.TestCase):
    def test_county_video_mv_separate_city_combined_and_pbx_counted(self):
        report=ratio_fixture()
        city,county=m.prepare_stock_tables(report)
        self.assertEqual(city[0]['视频监控'],10)
        self.assertEqual(city[0]['其他专线'],2)
        self.assertEqual(city[0]['总计'],12)
        self.assertEqual(county[0]['视频监控'],6)
        self.assertEqual(county[0]['行业视频MV专线'],4)
        self.assertEqual(county[0]['语音专线-融合云PBX'],2)
        self.assertEqual(county[0]['总计'],12)
        self.assertEqual(county[0]['quality_status'],'待核对')

    def test_next_month_reuses_unmerged_business_baseline(self):
        report=ratio_fixture();m.prepare_stock_tables(report)
        r=report['complaint_ratio'];r['baseline']=deepcopy(r['closing_stock'])
        r['county_movement_audit']=[]
        city,county=m.prepare_stock_tables(report)
        self.assertEqual(county[0]['视频监控'],6)
        self.assertEqual(county[0]['行业视频MV专线'],4)

    def test_missing_unmerged_source_blocks_invented_split(self):
        r=ratio_fixture()['complaint_ratio'];r['baseline']={}
        with self.assertRaisesRegex(ValueError,'无法反推'):
            m.split_county_products(r)

    def test_aggregate_mismatch_blocks_publication(self):
        report=ratio_fixture();report['complaint_ratio']['closing_stock']['counties']['杭州|上城']['stock']=13
        with self.assertRaisesRegex(ValueError,'合计不符'):
            m.prepare_stock_tables(report)

    def test_unknown_business_never_silently_dropped(self):
        with self.assertRaisesRegex(ValueError,'维护分类'):
            m.wide_row('杭州',{'新增未知产品':1},m.CITY_COLUMNS,1)

    def test_derived_other_not_double_counted(self):
        row=m.wide_row('杭州',{'互联网专线':10,'语音专线':2,'专用业务GPRS':3},m.CITY_COLUMNS,15)
        self.assertEqual(row['总计'],15)
        self.assertEqual(row['其他专线'],3)

    def test_column_aliases_and_exclusions(self):
        row=m.wide_row('上城',{'传输专线':3,'智能组网网络':100},m.COUNTY_COLUMNS,3)
        self.assertEqual(row['电路出租'],3)
        self.assertEqual(row['总计'],3)

    def test_negative_components_retained(self):
        row=m.wide_row('杭州',{'呼叫中心外包':-1,'互联网专线':10},m.CITY_COLUMNS,9)
        self.assertEqual(row['呼叫中心外包'],-1)

    def test_schema_has_both_tables_and_template_columns(self):
        sql=m.schema_sql()
        self.assertIn('result_after_sales_line_stock_city',sql)
        self.assertIn('result_after_sales_line_stock_county',sql)
        self.assertIn('`语音专线-融合云PBX` BIGINT',sql)
        self.assertIn('`行业视频MV专线` BIGINT',sql)


if __name__=='__main__':unittest.main()
