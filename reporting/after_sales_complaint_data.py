"""Read the latest successful exact-month after-sales result; never recalculate."""
import calendar
import json
from storage.database import connect


def read_after_sales_complaint(month):
    year, number = map(int, month.split('-'))
    start = month + '-01'
    end = f'{month}-{calendar.monthrange(year, number)[1]:02d}'
    with connect(None) as connection:
        exists = connection.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='after_sales_complaint_audit'").fetchone()
        if not exists:
            return None
        row = connection.execute(
            'SELECT a.result_json FROM after_sales_complaint_audit a JOIN metric_run r '
            'ON a.metric_run_id=r.metric_run_id WHERE a.report_month=? AND r.metric_code=? '
            "AND r.status='success' AND r.period_start=? AND r.period_end=? "
            'ORDER BY r.finished_at DESC,r.started_at DESC,r.metric_run_id DESC LIMIT 1',
            (month, 'after_sales_complaint_metrics', start, end)).fetchone()
    if not row:
        return None
    data = json.loads(row['result_json'])
    data.pop('details', None)
    data.pop('results', None)
    return data
