"""Import legacy monthly ratios once. No fabricated counts or line stocks."""
import calendar
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from storage.database import connect
from storage.metric_results import insert_results


def import_history(source):
    with connect() as db:
        for month, item in sorted(source.items()):
            year, number = map(int, month.split('-'))
            end = f'{month}-{calendar.monthrange(year, number)[1]:02d}'
            run = 'after_sales_history_' + month + '_v1'
            if db.execute('SELECT 1 FROM metric_run WHERE metric_run_id=?', (run,)).fetchone():
                continue
            results = []
            for city, value in [(None, item['province']), *item.get('cities', {}).items()]:
                if not math.isfinite(value) or value < 0:
                    raise ValueError(month)
                dim = dict(month=month)
                if city:
                    dim['city'] = city
                results.append(dict(metric_code='complaints_per_10000', dimension_type='city' if city else 'province',
                                    dimension=dim, numerator=None, denominator=None, metric_value=value))
            now = datetime.now(timezone.utc).isoformat()
            db.execute("""INSERT INTO metric_run(metric_run_id,metric_code,metric_version,period_start,period_end,
                       started_at,finished_at,status,source_runs) VALUES (?,?,?,?,?,?,?,?,?)""",
                       (run, 'after_sales_ratio_history', '1.0', month+'-01', end, now, now, 'success',
                        json.dumps([item['source']], ensure_ascii=False)))
            insert_results(db, 'after_sales_complaint_metrics', run, results)
            print(run, len(results))


if __name__ == '__main__':
    import_history(json.loads(Path(__file__).with_name('after_sales_history.json').read_text('utf-8-sig')))
