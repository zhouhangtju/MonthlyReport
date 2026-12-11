"""Exercise the required end-to-end calculation without platform/DB mutations."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from metrics.complaint import after_sales_complaint_metrics as m


def fixture():
    county_rows = [dict(city=city, county=city+'测试区', source_row=i,
        products={'互联网专线': 100}) for i, city in enumerate(m.CITIES, 3)]
    baseline = dict(month='2026-10', cities={city: dict(stock=100,
        products={'互联网专线': 100}) for city in m.CITIES}, county_source_rows=county_rows)
    complaints = [{'工单号': 'c1', '派单时间': '2026-11-01 00:00:00',
        '结单时间': '2026-11-01 01:00:00', '所属地市': '杭州市', '所属区县': '杭州测试区',
        '业务类别': '集客->专线专网->互联网专线', '客服流水号': 'serial1',
        '业务保障等级': '', '完成建议': '用户侧设备'}]
    movements = [{'订单号': 'o1', '订单结束时间': '2026-11-30 23:59:59', '订单状态': '已完成',
        '业务分类': '集客专线（省内）', '业务类型': '互联网专线', '订单类型': '开通',
        '地市': '杭州市', '区县名称': '杭州测试区'}]
    mapping = m.CountyMap((city, city+'测试区', city+'测试区') for city in m.CITIES)
    return complaints, movements, baseline, mapping


class WorkflowTests(unittest.TestCase):
    def test_default_file_run_calculates_overall_county_ratio_and_reuses_database(self):
        complaints, movements, baseline, mapping = fixture()
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            mapping_file = Path(directory) / 'mapping.xlsx'
            mapping_file.write_bytes(b'fixture mapping')
            stack.enter_context(patch.object(m, 'load_sources', return_value=(complaints, ['eoms-run'])))
            stack.enter_context(patch.object(m, 'load_movements', return_value=(movements, ['orch-run'])))
            previous = stack.enter_context(patch.object(m, 'load_previous_stock', return_value=baseline))
            stack.enter_context(patch.object(m, 'aliases_from_file', return_value={}))
            stack.enter_context(patch.object(m.CountyMap, 'from_file', return_value=mapping))
            save = stack.enter_context(patch.object(m, 'save_report'))
            report = m.run('2026-11', mode='file', output_dir=directory, city_mapping=mapping_file)
            save.assert_not_called()
            previous.assert_called_once_with('2026-11', None)
            self.assertEqual(report['source_runs'], ['eoms-run', 'orch-run'])
            ratio = report['complaint_ratio']
            self.assertEqual(ratio['province']['closing_stock'], 1101)
            self.assertAlmostEqual(ratio['province']['complaints_per_10000'], 10000/1101)
            county = next(row for row in ratio['counties'] if row['city']=='杭州')
            self.assertEqual(county['closing_stock'], 101)
            self.assertAlmostEqual(county['complaints_per_10000'], 10000/101)
            stock_city, stock_county = m.prepare_stock_tables(deepcopy(report))
            self.assertEqual(stock_city[-1]['总计'], 1101)
            self.assertEqual(stock_county[-1]['总计'], 1101)
            saved = json.loads(Path(report['output_file']).read_text('utf-8'))
            self.assertIn('complaint_ratio', saved)
            self.assertTrue(Path(report['output_file']).with_suffix('.xlsx').exists())
            self.assertFalse(any('business' in r['dimension_type'] for r in report['results']))

    def test_missing_movements_never_publishes_partial_results(self):
        with patch.object(m, 'load_sources', return_value=([], ['eoms-run'])), \
             patch.object(m, 'load_movements', side_effect=ValueError('完整月份缺失')), \
             patch.object(m, 'save_report') as save, patch.object(m, 'export_excel') as export:
            with self.assertRaisesRegex(ValueError, '完整月份'):
                m.run('2026-11', mode='both')
            save.assert_not_called()
            export.assert_not_called()

    def test_missing_previous_stock_never_publishes_partial_results(self):
        with patch.object(m, 'load_sources', return_value=([], ['eoms-run'])), \
             patch.object(m, 'load_movements', return_value=([], ['orch-run'])), \
             patch.object(m, 'load_previous_stock', side_effect=ValueError('缺少上月基数')), \
             patch.object(m, 'save_report') as save:
            with self.assertRaisesRegex(ValueError, '缺少上月基数'):
                m.run('2026-11', mode='database')
            save.assert_not_called()

    def test_cli_no_longer_accepts_opt_in_flag(self):
        with patch('sys.argv', ['after_sales_complaint_metrics.py', '--month', '2026-11',
                '--with-complaint-ratio']), patch.object(m, 'run') as run, \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                m.main()
            self.assertEqual(error.exception.code, 2)
            run.assert_not_called()

    def test_cli_plain_month_uses_unified_run(self):
        with patch('sys.argv', ['after_sales_complaint_metrics.py', '--month', '2026-11']), \
             patch.object(m, 'run', return_value={}) as run, contextlib.redirect_stdout(io.StringIO()):
            m.main()
            run.assert_called_once_with('2026-11', 'both', None, line_stock_baseline=None,
                line_stock_compare=None, city_mapping=None)

    def test_database_mode_saves_report_only_after_required_ratio_is_attached(self):
        def attach(report, *args, **kwargs):
            report['complaint_ratio'] = {'completed': True}

        def save(report):
            self.assertTrue(report['complaint_ratio']['completed'])
            return 'after_sales_test'

        with patch.object(m, 'load_sources', return_value=([], ['eoms-run'])), \
             patch.object(m, 'attach_ratio', side_effect=attach) as required, \
             patch.object(m, 'save_report', side_effect=save), patch.object(m, 'export_excel') as export:
            report = m.run('2026-11', mode='database')
            self.assertEqual(report['metric_run_id'], 'after_sales_test')
            required.assert_called_once()
            export.assert_not_called()


if __name__ == '__main__':
    unittest.main()
