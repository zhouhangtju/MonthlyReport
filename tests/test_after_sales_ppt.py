import unittest
from unittest.mock import Mock, patch

from reporting.after_sales_complaint_data import history, months_through, read_after_sales_complaint


class ComplaintSlideTest(unittest.TestCase):
    def test_year_boundary(self):
        months = list(months_through('2027-01'))
        self.assertEqual(len(months), 13)
        self.assertEqual(months[0], '2026-01')
        self.assertEqual(months[-2:], ['2026-12', '2027-01'])

    def test_history_does_not_mix_batches_or_fill_missing_with_zero(self):
        db = Mock()
        db.execute.return_value.fetchall.return_value = [
            dict(report_month='2026-10', metric_run_id=run, city=city, metric_value=value)
            for run, city, value in [('new', None, 9.7), ('new', '杭州', 0),
                                     ('old', '杭州', 8), ('old', '舟山', 7)]]
        results = history(db, '2026-12')
        self.assertNotIn('2026-12', results)
        self.assertEqual(results['2026-11'], {})
        self.assertEqual(results['2026-10'], dict(province=9.7, cities={'杭州': 0}, source='new'))
        self.assertEqual(results['2026-09'], {})

    @patch('reporting.after_sales_complaint_data.connect')
    def test_only_final_results_are_read(self, connect):
        db = connect.return_value.__enter__.return_value
        db.execute.return_value.fetchone.return_value = dict(metric_run_id='run', metric_version='1.6.2', source_runs='[]')
        db.execute.return_value.fetchall.return_value = []
        with self.assertWarnsRegex(UserWarning, '不完整'):
            self.assertIsNone(read_after_sales_complaint('2026-11'))
        for call in db.execute.call_args_list:
            self.assertNotIn('audit', call.args[0])
            self.assertNotIn('result_json', call.args[0])

    def test_sla_hours_are_persisted(self):
        from metrics.complaint.after_sales_complaint_metrics import calculate
        rows = calculate([], '2026-11')['results']
        self.assertEqual({r['dimension']['level']:r['metric_value'] for r in rows
                          if r['metric_code']=='sla_standard_hours'}, {'AAA':2, 'AA':4, 'A':6, '普通':8})
