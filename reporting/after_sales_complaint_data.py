"""Build the complaint slide exclusively from metric_run and final result rows."""
import calendar
import json
import warnings

from storage.database import connect


def months_through(month):
    year, number = map(int, month.split('-'))
    for i in range(12, -1, -1):
        y, m = divmod(year * 12 + number - 1 - i, 12)
        yield f'{y:04d}-{m+1:02d}'


def history(connection, month):
    months = list(months_through(month))
    rows = connection.execute("""
        SELECT t.month AS report_month, r.metric_run_id, t.city, t.metric_value
        FROM metric_run r JOIN result_after_sales_complaint t ON t.metric_run_id=r.metric_run_id
        WHERE t.month>=? AND t.month<?
          AND r.metric_code IN ('after_sales_complaint_metrics','after_sales_ratio_history')
          AND r.status='success' AND r.period_start=CONCAT(t.month,'-01')
          AND r.period_end=LAST_DAY(r.period_start)
          AND t.metric_code='complaints_per_10000' AND t.dimension_type IN ('province','city')
        ORDER BY (r.metric_code='after_sales_complaint_metrics') DESC,
                 r.finished_at DESC,r.started_at DESC,r.metric_run_id DESC
    """, (months[0], month)).fetchall()
    found = {}
    for row in rows:
        key = row['report_month']
        item = found.setdefault(key, dict(source=row['metric_run_id'], cities={}))
        if item['source'] != row['metric_run_id']:
            continue
        if row['city']:
            item['cities'][row['city']] = row['metric_value']
        else:
            item['province'] = row['metric_value']
    return {key: found.get(key, {}) for key in months[:-1]}


def assemble(month, run, rows, past):
    groups = {kind: {} for kind in ('province', 'city', 'level', 'reason')}
    for row in rows:
        group = groups[row['dimension_type']]
        key = row['city'] or row['assurance_level'] or row['reason_category']
        group.setdefault(key, {})[row['metric_code']] = row['metric_value']
    p = groups['province'].get(None, {})
    required = ('complaint_count', 'average_processing_hours', 'sla_exceeded_count', 'sla_evaluated_count')
    if (not all(k in p for k in required) or len(groups['city']) != 11 or
            set(groups['level']) != {'AAA','AA','A','普通'} or not groups['reason'] or
            any('average_processing_hours' not in v or 'complaint_count' not in v for v in groups['city'].values()) or
            any(v.get('sla_standard_hours') is None or 'average_processing_hours' not in v for v in groups['level'].values())):
        warnings.warn(f'{month} 售后投诉结果不完整，请用 1.6.2 或以上版本重新计算')
        return None
    province = {k: int(p[k]) for k in required if k != 'average_processing_hours'}
    avg = province['average_hours'] = p['average_processing_hours']
    cities = [dict(city=c, complaint_count=int(v['complaint_count']), average_hours=v['average_processing_hours'])
              for c, v in groups['city'].items()]
    ranking = sorted((r for r in cities if r['average_hours'] is not None), key=lambda r:r['average_hours'])
    narrative = f'{int(month[-2:])}月全省投诉处理平均时长{avg:.1f}小时。' if avg is not None else f'{int(month[-2:])}月暂无有效投诉处理时长。'
    if ranking:
        low, high = ranking[0], ranking[-1]
        narrative += f"{low['city']}处理时长最短为{low['average_hours']:.1f}小时，{high['city']}最长为{high['average_hours']:.1f}小时。"
    levels = [dict(level=k, standard_hours=v['sla_standard_hours'], average_hours=v['average_processing_hours'])
              for k, v in groups['level'].items()]
    reasons = [dict(category=k, count=int(v['reason_count'])) for k, v in groups['reason'].items() if v.get('reason_count')]
    reasons.sort(key=lambda r: -r['count'])
    ratio = dict(province=dict(complaints_per_10000=p.get('complaints_per_10000')),
                 cities=[dict(city=c, complaints_per_10000=v.get('complaints_per_10000')) for c,v in groups['city'].items()])
    missing = [key+'全省' for key, entry in past.items() if entry.get('province') is None]
    prior = max(past)
    for key, values in [(prior, past[prior].get('cities', {})),
                        (month, {r['city']:r['complaints_per_10000'] for r in ratio['cities']})]:
        missing.extend(key+c for c in groups['city'] if values.get(c) is None)
    if p.get('complaints_per_10000') is None:
        missing.append(month+'全省')
    if missing:
        warnings.warn('缺少万投比，图表留空：'+'、'.join(missing))
    sla = f"共评估{province['sla_evaluated_count']}单，超时{province['sla_exceeded_count']}单。"
    return dict(metric_run_id=run['metric_run_id'], metric_version=run['metric_version'],
                source_runs=json.loads(run['source_runs']), quality=dict(missing_ratios=missing),
                province=province, cities=cities, city_ranking=ranking[::-1], levels=levels,
                narrative=narrative, sla_narrative=sla, reason_top5=reasons[:5], complaint_ratio=ratio, history=past)


def read_after_sales_complaint(month):
    end = f'{month}-{calendar.monthrange(*map(int, month.split("-")))[1]:02d}'
    with connect(None) as connection:
        run = connection.execute("""
            SELECT metric_run_id,metric_version,source_runs FROM metric_run
            WHERE metric_code='after_sales_complaint_metrics' AND status='success'
            AND period_start=? AND period_end=?
            ORDER BY finished_at DESC,started_at DESC,metric_run_id DESC LIMIT 1
        """, (month+'-01', end)).fetchone()
        if not run:
            return None
        rows = connection.execute("""
            SELECT metric_code,dimension_type,city,assurance_level,reason_category,metric_value
            FROM result_after_sales_complaint WHERE metric_run_id=? AND month=?
            AND dimension_type IN ('province','city','level','reason') ORDER BY result_id
        """, (run['metric_run_id'], month)).fetchall()
        return assemble(month, run, rows, history(connection, month))
