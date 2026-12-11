"""Synthetic regression: run with python -m metrics.opening.daily.test_simulation."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import load_workbook
from metrics.opening import dedicated_line_metrics as dev
from metrics.opening import automation_intermediate as auto
from metrics.opening import process_log_backfill as logs
from . import run_opening as entry, calculate_automation, calculate_development, load_history
from .split_evidence import dump, workbook, annotate, batches


class Simulation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.mapping_file = self.root / 'map.xlsx'
        workbook(self.mapping_file, [{'地市': c, '区县': '测试县', '标准区县': '测试县'} for c in dev.CITY_ORDER])
        self.mapping = entry.citydev.load_county_mapping(self.mapping_file)
        rows = []
        products = {'互联网专线': dev.ALL_PRODUCTS[0], 'MPLS-VPN专线': dev.MPLS_PRODUCTS[0],
                    '传输专线': dev.TRANSMISSION_PRODUCTS[0], '行业视频MV专线': '视频产品'}
        for ci, city in enumerate(dev.CITY_ORDER):
            for bi, business in enumerate(sorted(auto.INTERMEDIATE_BUSINESSES)):
                for ai, (kind, adjustment) in enumerate((('开通',''), ('变更','移机'), ('拆除',''),
                                                         ('变更','停机'), ('变更','复机'))):
                    row = dict.fromkeys(sorted(set(dev.READ_COLUMNS) | set(auto.COLUMNS)), '')
                    row.update(订单号=f'T-{ci}-{bi}-{ai}', 订单结束时间='2026-09-30 23:59:59',
                               订单状态='已完成', 业务类型=business, 订单类型=kind, 调整类型=adjustment,
                               地市=city, 产品名称=products[business], 区县名称='测试县', 主题='测试')
                    for field in (*auto.OPENING_CLEAN_FIELDS, '资源查询受理人'):
                        row[field] = '自动处理'
                    rows.append(row)
        rows.append(dict(rows[0], 订单号='UNKNOWN-PRODUCT', 业务类型='互联网专线', 订单类型='开通', 产品名称='未列名产品', 区县名称='未知'))
        rows.append(dict(rows[0], 订单号='OTHER-MOVE', 订单类型='变更', 调整类型='其他'))
        rows.append(dict(rows[0]))
        rows[-1]['受理人'] = '/'
        self.rows = [annotate(r, self.mapping) for r in rows]
        self.input = self.root / 'input'
        workbook(self.input / 'orders.xlsx', rows)
        self.assets = self.root / 'assets.csv'
        with self.assets.open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['二级编排工单号', '环节名称', '结束时间', '处理人', '处理意见'])
            writer.writerow([rows[0]['订单号'], '组网方案', '2026-09-01', '人工', '工程施工'])
            writer.writerow([rows[0]['订单号'], '组网方案', '2026-09-02', '自动处理1', ''])
        self.history = self.root / 'history.json'
        history = []
        for offset in range(-12, 0):
            month = dev.shift_month('2026-09', offset)
            old = [dict(r, 订单结束时间=month + '-10 12:00:00') for r in rows]
            volume = calculate_development.Volumes('2026-09', self.mapping)
            items, _ = dev.summarize_month(batches(old), month, city_volumes=volume)
            items.extend(r for group in volume.by_city.values() for r in group)
            self.assertTrue(load_history.complete(items, month))
            history.extend(items)
        dump(self.history, {'results': history, 'missing_months': []})

    def tearDown(self):
        self.temp.cleanup()

    def args(self, section='both'):
        return entry.parser().parse_args(['--file', '--month', '2026-09', '--section', section,
             '--input-dir', str(self.input), '--history-file', str(self.history),
             '--asset-csv', str(self.assets), '--county-map', str(self.mapping_file),
             '--output-dir', str(self.root / 'output'), '--use-existing-cookie'])

    def fetch(self, order):
        return {'data': [{'taskDisplayName': s, 'updateDate': '2026-09-30 12:00:00',
                          'updater': '自动处理2'} for s in auto.ASSET_STAGES]}

    def test_end_to_end_and_parity(self):
        with patch('storage.database.initialize', side_effect=AssertionError('No initialize')), \
             patch('storage.database.connect', side_effect=AssertionError('No DB')), \
             patch.object(logs, '_fetch_logs', side_effect=AssertionError('No real network')):
            outcome = entry.run(self.args(), fetch_logs=self.fetch)
        self.assertEqual(outcome['status'], 'completed')
        output = Path(outcome['results'])
        self.assertEqual(len(list(output.rglob('*.xlsx'))), 24)
        result = json.loads((output / '业务发展/地市/杭州.json').read_text('utf-8'))['results']
        county_started = False
        for r in result:
            self.assertEqual(r['dimension']['city'], '杭州市')
            if r['dimension'].get('county'):
                county_started = True
            else:
                self.assertFalse(county_started)
        current = [r for r in result if r['metric_code']=='internet_opening_orders' and r['dimension'].get('month')=='2026-09']
        total = next(r['numerator'] for r in current if r['dimension_type']=='month_city')
        self.assertEqual(total, sum(r['numerator'] for r in current if r['dimension_type']=='month_city_county'))
        province = json.loads((output / '业务发展/省级/全省.json').read_text('utf-8'))['results']
        internet = next(r for r in province if r['metric_code']=='internet_opening_orders' and r['dimension']=={'month':'2026-09'})
        self.assertEqual(internet['numerator'], 12)
        history = json.loads(self.history.read_text('utf-8'))
        expected = dev.calculate_month_batches([('2026-09', batches(self.rows))], '2025-10', '2026-09', history['results'])
        lookup = {dev._result_key(r): r for r in expected['results']}
        for row in province:
            self.assertEqual(row, lookup[dev._result_key(row)])
        built, audit = calculate_automation.build(self.rows, self.assets)
        self.assertEqual(audit['duplicate_rows'], 1)
        self.assertEqual(audit['excluded_rows'], 1)
        for row in built:
            fills, _ = logs.resolve_log_fills(self.fetch(row['订单号']), auto.pending_asset_stages(row))
            row.update(fills)
        expected = []
        for prefix in auto.BUSINESS_GROUPS:
            expected.extend(auto.aggregate(built, '2026-09', prefix))
            if prefix != 'video':
                expected.extend(auto.aggregate_stop_resume(built, '2026-09', prefix))
        actual = json.loads((output / '专线自动情况/省级/全省.json').read_text('utf-8'))['results']
        self.assertEqual(actual, [r for r in expected if r['dimension'].get('city') in (None, '全省合计')])
        for path in output.rglob('*.xlsx'):
            wb = load_workbook(path, read_only=True)
            self.assertGreater(len(list(wb.active.values)), 1)
            wb.close()
        self.assertFalse((self.root / 'output/.lock').exists())

    def test_failure_no_publish_and_missing_history(self):
        def failed(order):
            raise RuntimeError('invalid login')
        with self.assertRaises(RuntimeError):
            entry.run(self.args('automation'), fetch_logs=failed)
        self.assertFalse((self.root / 'output/results').exists())
        self.assertTrue(list((self.root / 'output/failed').glob('*/manifest.json')))
        history = {'results': [], 'missing_months': [dev.shift_month('2026-09', i) for i in range(-12, 0)]}
        province, _, _, audit = calculate_development.calculate(self.rows, '2026-09', self.mapping, history)
        for r in province:
            if 'comparison' in r['dimension_type'] or r['dimension_type'].startswith('rolling_'):
                self.assertIsNone(r['metric_value'])
        self.assertEqual(len(audit['missing_months']), 12)
        with self.assertRaises(ValueError):
            entry.dates('2099-10')

    def test_logs_absent_blank_and_no_data(self):
        from .backfill_process_logs import backfill
        rows = [{'订单号': 'NO-DATA', **dict.fromkeys(auto.ASSET_STAGES, '')},
                {'订单号': 'BLANK', **dict.fromkeys(auto.ASSET_STAGES, '')}]
        def fetch(order):
            if order == 'NO-DATA':
                raise logs.NoDataFound('not visible')
            return {'data':[{'taskDisplayName':'组网方案', 'updateDate':'2026-09-30 12:00:00', 'updater':''}]}
        audit = backfill(rows, self.root/'logs', Path('unused'), fetch=fetch)
        self.assertTrue(all(rows[0][s]=='/' for s in auto.ASSET_STAGES))
        self.assertEqual(rows[1]['组网方案'], '')
        self.assertEqual(rows[1]['资源反馈'], '/')
        self.assertEqual(audit['no_data_orders'], 1)

    def test_history_read_only_summary_and_raw_fallback(self):
        archived = json.loads(self.history.read_text('utf-8'))['results']
        summary = [dict(r, dimension_value=json.dumps(r['dimension'])) for r in archived
                   if r['dimension'].get('month') == '2025-09']
        for r in summary:
            r.pop('dimension')
        raw = [dict(self.rows[0], 订单号='ONLY-RAW', 订单结束时间='2025-10-01 00:00:00')]
        statements = []
        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def execute(self, sql, params=()):
                statements.append(sql)
                if not sql.startswith(('SELECT ', 'SET TRANSACTION ', 'START TRANSACTION ')):
                    raise AssertionError(sql)
                if 'orch_opening_monthly_summary' in sql:
                    self.data = [dict(r) for r in summary] if params[1] == '2025-09' else []
                elif 'FROM orch_opening WHERE' in sql:
                    self.data = raw if params[0] == '' and params[1] == '2025-10-01' else []
                else:
                    self.data = []
            def fetchall(self): return self.data
        class Connection:
            rolled_back = False
            closed = False
            def cursor(self): return Cursor()
            def rollback(self): self.rolled_back = True
            def close(self): self.closed = True
        conn = Connection()
        with patch('pymysql.connect', return_value=conn):
            history = load_history.load('2026-09', self.mapping, self.root/'history-output')
        self.assertEqual(history['sources']['2025-09'], 'orch_opening_monthly_summary')
        self.assertEqual(history['sources']['2025-10'], 'orch_opening')
        self.assertEqual(len(history['missing_months']), 10)
        self.assertTrue(conn.rolled_back and conn.closed)
        self.assertIn('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY', statements)
        self.assertTrue(load_history.complete([r for r in history['results'] if r['dimension'].get('month')=='2025-10'], '2025-10'))


if __name__ == '__main__':
    unittest.main()
