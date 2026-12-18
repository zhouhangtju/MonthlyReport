"""售后投诉（自然月或自定义周期）：投诉量、处理时长、SLA、原因、存量递推和地市/区县万投比。"""
import argparse
import calendar
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from metrics.installation.common import identifier, parse_time, text
from storage.database import connect
from metrics.complaint.fault_city import CITIES, ENDPOINT, resolve_fault_city
from metrics.complaint.after_sales_sources import covered_runs, complaint_period, file_rows
from storage.metric_results import insert_results

OWNER = 'after_sales_complaint_metrics'
VERSION = '1.7.0'

LEVELS = ('AAA', 'AA', 'A', '普通')
SLA_HOURS = {'AAA': 2, 'AA': 4, 'A': 6, '普通': 8}
# Specific user-side/network-side categories precede generic equipment faults.
REASON_RULES = (
    ('非集客业务', ('非集团客户', '非集客业务', '非集团业务', '非集客')),
    ('用户现场测试正常', ('用户现场测试正常', '现场测试正常')),
    ('用户侧内部线缆', ('用户侧内部线缆', '用户侧内部线路', '用户内部线缆')),
    ('用户侧设备', ('用户侧设备', '用户设备故障')),
    ('用户侧断电', ('用户侧断电', '用户断电', '用户侧停电')),
    ('用户侧调测', ('用户侧调测', '用户侧调试')),
    ('用户新需求', ('用户新需求', '客户新增需求')),
    ('网络侧工程调测', ('网络侧工程调测', '网络侧工程调试')),
    ('连接件故障', ('连接件故障', '跳纤故障', '尾纤故障', '接头故障', '连接件')),
    ('光缆故障', ('光缆故障', '光纤故障', '光缆中断', '光纤中断', '外线光缆', '传输->光缆->中断', '传输->光缆->受损')),
    ('设备故障', ('设备故障',)),
    ('其他', ('其他',)),
)
REASONS = ('非集客业务', '光缆故障', '连接件故障', '其他', '设备故障', '网络侧工程调测',
           '用户侧断电', '用户侧内部线缆', '用户侧设备', '用户侧调测', '用户现场测试正常', '用户新需求')


def bounds(month):
    date = datetime.strptime(month, '%Y-%m')
    if date.strftime('%Y-%m') != month:
        raise ValueError('月份格式必须为YYYY-MM')
    return month + '-01', f'{month}-{calendar.monthrange(date.year, date.month)[1]:02d}'


def normalize_level(value):
    value = ''.join(text(value).upper().split()).replace('Ａ', 'A')
    if value.lower() in ('', '/', 'null', 'none', 'nan'):
        return '普通'
    return value.removesuffix('级')


def classify_reason(value):
    value = ''.join(text(value).split())
    matches = [(category, word) for category, words in REASON_RULES
               for word in words if word in value]
    if not matches and value.endswith('传输->光缆'):
        matches.append(('光缆故障', '传输->光缆'))
    categories = list(dict.fromkeys(category for category, _ in matches))
    return (categories[0] if categories else '未匹配', categories,
            list(dict.fromkeys(word for _, word in matches)))


def result(code, kind, dimension, numerator, denominator=None):
    value = numerator / denominator if denominator else None
    if denominator is None:
        value = numerator
    return dict(metric_code=code, dimension_type=kind, dimension=dimension,
                numerator=numerator, denominator=denominator, metric_value=value)


def summary(details, city=None, level=None):
    rows = [row for row in details if row['in_scope']
            and (city is None or row['city'] == city)
            and (level is None or row['level'] == level)]
    timed = [row for row in rows if row['duration_hours'] is not None]
    assessed = [row for row in timed if row['sla_exceeded'] is not None]
    hours = sum(row['duration_hours'] for row in timed)
    return dict(city=city, level=level, complaint_count=len(rows), valid_duration_count=len(timed),
                total_duration_hours=hours, average_hours=hours / len(timed) if timed else None,
                standard_hours=SLA_HOURS.get(level), sla_evaluated_count=len(assessed),
                sla_exceeded_count=sum(row['sla_exceeded'] for row in assessed))


def calculate(rows, month, source_runs=(), city_reviews=None, *, period=None, city=None):
    reviews = dict(city_reviews or {})
    start, end = period or bounds(month)
    scope = (city,) if city else CITIES
    details, quality = [], Counter()
    seen = set()
    for source in rows:
        order = text(source.get('工单号'))
        if order in seen and order:
            raise ValueError(f'工单号重复：{order}')
        seen.add(order)
        created = parse_time(source.get('派单时间'))
        municipality = text(source.get('所属地市')).removesuffix('市')
        level = normalize_level(source.get('业务保障等级'))
        row = dict(order_id=order, city=municipality, original_city=municipality,
                   fault_location='', a_city=None, z_city=None, city_status='所属地市',
                   city_review=False, reason_source='', original_level=source.get('业务保障等级'),
                   level=level, entry_time=source.get('派单时间'), closing_time=source.get('结单时间'),
                   completion_advice=text(source.get('完成建议')), in_scope=False,
                   exclusion_reason='', duration_hours=None, duration_status='未评估',
                   standard_hours=SLA_HOURS.get(level), sla_exceeded=None, excess_hours=None,
                   reason_category=None, matched_categories=[], matched_keywords=[])
        # Apply business scope in the user's specified order. Match the keyword
        # anywhere in the category path, rather than requiring exact equality.
        if not identifier(source.get('客服流水号')):
            row['exclusion_reason'] = '客服流水号为空，自建工单'
        elif '专线专网' not in text(source.get('业务类别')):
            row['exclusion_reason'] = '不属于专线专网'
        elif created is None or not start <= created.strftime('%Y-%m-%d') <= end:
            row['exclusion_reason'] = '录入时间无效或不在统计月'
        elif municipality not in CITIES:
            row['exclusion_reason'] = '所属地市未归属浙江11地市'
        elif not text(row['closing_time']):
            row['exclusion_reason'] = '结单时间为空'
        if row['exclusion_reason']:
            if city and municipality != city:
                continue
            quality[row['exclusion_reason']] += 1
            details.append(row)
            continue
        resolve_fault_city(row, source, reviews)
        if city and row['city'] != city:
            continue
        if row['city_review']:
            quality['地市待复核'] += 1
        if row['city'] != municipality:
            quality['地市修正'] += 1
        row['in_scope'] = True
        finished = parse_time(source.get('结单时间'))
        if finished is None:
            row['duration_status'] = '结单时间缺失或无效'
        elif finished < created:
            row['duration_status'] = '结束早于录入时间'
        else:
            row['duration_hours'] = (finished - created).total_seconds() / 3600
            row['duration_status'] = '有效'
            if level in SLA_HOURS:
                row['sla_exceeded'] = row['duration_hours'] > SLA_HOURS[level]
                row['excess_hours'] = max(0, row['duration_hours'] - SLA_HOURS[level])
        quality[row['duration_status']] += 1
        if level not in SLA_HOURS:
            quality['未知保障等级'] += 1
        if identifier(row['completion_advice']):
            category, categories, keywords = classify_reason(row['completion_advice'])
            row['reason_source'] = '完成建议'
            if category == '未匹配':
                for field in ('结单意见', '附加报结信息'):
                    evidence = re.search(r'光缆(?:受损|故障|中断|断裂)', text(source.get(field)))
                    if evidence and not re.search(r'无|未发现|排除|不是|非|不存在', evidence.string[max(0,evidence.start()-5):evidence.start()]):
                        category = '光缆故障'
                        categories, keywords = [category], [evidence[0]]
                        row['reason_source'] = field
                        break
            row.update(reason_category=category, matched_categories=categories, matched_keywords=keywords)
            quality['原因样本'] += 1
            if category == '未匹配':
                quality['原因未匹配'] += 1
            if len(categories) > 1:
                quality['原因多类命中'] += 1
        else:
            quality['完成建议为空'] += 1
        details.append(row)
    if reviews:
        raise ValueError(f'复核工单不在本期可复核范围：{sorted(reviews)}')
    province = None if city else summary(details)
    cities = [summary(details, city=city) for city in scope]
    city_levels = [summary(details, city=city, level=level) for city in scope for level in LEVELS]
    levels = city_levels if city else [summary(details, level=level) for level in LEVELS]
    reason_counts = Counter(row['reason_category'] for row in details if row['in_scope'] and row['reason_category'])
    reasons = [dict(category=name, count=reason_counts[name],
                    share=reason_counts[name] / quality['原因样本'] if quality['原因样本'] else None)
               for name in REASONS]
    ranked = sorted((row for row in reasons if row['count']),
                    key=lambda row: (-row['count'], REASONS.index(row['category'])))
    results = []
    base = {} if period else dict(month=month)
    if city:
        base['city'] = city
        for item in reasons:
            item['city'] = city
    groups = [('city', cities), ('city_level', city_levels)] if city else [
        ('province', [province]), ('city', cities), ('level', levels), ('city_level', city_levels)]
    for kind, summaries in groups:
        for item in summaries:
            dim = dict(base)
            for key in ('city', 'level'):
                if item[key] is not None:
                    dim[key] = item[key]
            results.extend([
                result('average_processing_hours', kind, dim, item['total_duration_hours'], item['valid_duration_count']),
                result('complaint_count', kind, dim, item['complaint_count']),
                result('sla_exceeded_count', kind, dim, item['sla_exceeded_count']),
                result('sla_evaluated_count', kind, dim, item['sla_evaluated_count']),
            ])
    for level in LEVELS:
        results.append(result('sla_standard_hours', 'city_level' if city else 'level', dict(base, level=level), SLA_HOURS[level]))
    reason_kind = 'city_reason' if city else 'reason'
    for item in reasons:
        results.append(result('reason_count', reason_kind, dict(base, category=item['category']), item['count']))
        results.append(result('reason_share', reason_kind, dict(base, category=item['category']), item['count'], quality['原因样本']))
    valid_cities = sorted((row for row in cities if row['average_hours'] is not None), key=lambda row: (row['average_hours'], CITIES.index(row['city'])))
    ranking = list(reversed(valid_cities))
    average = (cities[0] if city else province)['average_hours']
    narrative = f'{int(month[-2:])}月全省投诉处理平均时长{average:.1f}小时。' if average is not None else f'{int(month[-2:])}月暂无有效投诉处理时长。'
    if period or city:
        label = f'{start}至{end}' if period else month
        narrative = label + (city or '全省') + (f'投诉处理平均时长{average:.1f}小时。' if average is not None else '暂无有效投诉处理时长。')
    if valid_cities and not city:
        shortest = valid_cities[0]
        longest = valid_cities[-1]
        narrative += f"{shortest['city']}处理时长最短为{shortest['average_hours']:.1f}小时，{longest['city']}最长为{longest['average_hours']:.1f}小时。"
    exceeded = [row for row in city_levels if row['sla_exceeded_count']]
    sla_text = '；'.join(f"{row['city']}有{row['sla_exceeded_count']}单{row['level']}等级专线未达到SLA处理时限要求" for row in exceeded)
    owner = OWNER + ('_custom' if period else '') + ('_' + city if city else '')
    return dict(metric_code=owner, city=city, custom_period=bool(period), metric_version=VERSION, report_month=month, period_start=start, period_end=end,
                source_runs=list(source_runs), rules=dict(entry_time='派单时间（接口createTime，即录入时间）',
                    end_time='结单时间', time_basis='自然经过小时', sla_hours=SLA_HOURS,
                    city_reviews={k:v for k,v in (city_reviews or {}).items() if not city or v == city}, reason_field='完成建议，未匹配时核对结单意见和附加报结信息', reason_rules=REASON_RULES, reason_order=REASONS,
                    scope='客服流水号非空，业务类别包含专线专网，浙江11地市，结单时间非空，不额外限定工单状态'),
                province=province, cities=cities, levels=levels, city_levels=city_levels,
                reasons=reasons, reason_top5=ranked[:5], quality=dict(quality), details=details,
                results=results, narrative=narrative, sla_narrative=sla_text or '可评估工单未发现超过SLA标准的记录。',
                city_ranking=ranking)


def load_sources(month, period=None):
    start, end = period or bounds(month)
    with connect(None) as connection:
        connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        connection.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT')
        if period:
            return complaint_period(connection, start, end)
        rows = [dict(row) for row in connection.execute(
            'SELECT * FROM eoms_complaint WHERE `派单时间`>=? AND `派单时间`<DATE_ADD(?,INTERVAL 1 DAY) ORDER BY `工单号`', (start, end)).fetchall()]
        sources = [row['last_run_id'] for row in connection.execute(
            'SELECT DISTINCT a.last_run_id FROM raw_record_audit a JOIN eoms_complaint e '
            'ON a.source_record_id COLLATE utf8mb4_unicode_ci=e.`工单号` COLLATE utf8mb4_unicode_ci WHERE a.dataset_code=? AND e.`派单时间`>=? '
            'AND e.`派单时间`<DATE_ADD(?,INTERVAL 1 DAY)', ('eoms_complaint', start, end)).fetchall()]
    if not sources:
        raise ValueError('该统计月缺少可追溯的EOMS投诉入库记录，请先采集或导入')
    return rows, sorted(sources)


def save_report(report):
    # This module uses the existing metric_run audit contract and only creates
    # its own tables, so unrelated legacy source layouts cannot block a run.
    stock_tables = prepare_stock_tables(report) if report.get('complaint_ratio') else None
    with connect(None) as connection:
        connection.executescript((ROOT / 'sql/create_after_sales_complaint_metrics.sql').read_text('utf-8'))
        if stock_tables:
            connection.executescript((ROOT / 'sql/create_after_sales_line_stock_results.sql').read_text('utf-8'))
    run = 'after_sales_' + uuid.uuid4().hex
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with connect(None) as connection:
        connection.execute('INSERT INTO metric_run(metric_run_id,metric_code,metric_version,period_start,period_end,started_at,status,source_runs) VALUES (?,?,?,?,?,?,?,?)',
                           (run, report['metric_code'], VERSION, report['period_start'], report['period_end'], now, 'running', json.dumps(report['source_runs'])))
    try:
        stored = dict(report, metric_run_id=run)
        with connect(None) as connection:
            insert_results(connection, OWNER, run, report['results'])
            if stock_tables:
                insert_stock_tables(connection, run, report['report_month'], stock_tables)
            connection.execute('INSERT INTO after_sales_complaint_audit(metric_run_id,report_month,result_json) VALUES (?,?,?)',
                               (run, report['report_month'], json.dumps(stored, ensure_ascii=False, allow_nan=False)))
            connection.execute('UPDATE metric_run SET finished_at=?,status=? WHERE metric_run_id=?', (datetime.now(timezone.utc).isoformat(timespec='seconds'), 'success', run))
        return run
    except Exception as exc:
        with connect(None) as connection:
            connection.execute('UPDATE metric_run SET finished_at=?,status=?,error_message=? WHERE metric_run_id=?', (datetime.now(timezone.utc).isoformat(timespec='seconds'), 'failed', str(exc), run))
        raise


# 月末存量递推及总体万投比

RULE_VERSION = 'line_stock_rollforward_v2'
EXCLUDED = ('e企组网', '专线卫视', '专线卫士', '行业视频专线版', '智能组网网络')


def previous_month(month):
    return (date.fromisoformat(month + '-01') - timedelta(days=1)).strftime('%Y-%m')


def norm(value):
    return ''.join(text(value).split()).replace('(', '（').replace(')', '）').lower()


def city_name(value):
    return text(value).removeprefix('浙江省').removesuffix('市')


def product_name(value):
    value = norm(value)
    return {'电路出租': '传输专线', '行业视频mv专线': '视频监控'}.get(value, value)


def excluded(value):
    return any(word in norm(value) for word in EXCLUDED)


def aliases_from_file(path):
    from openpyxl import load_workbook
    mapping = defaultdict(set)
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb.active.values
        headers = list(next(rows))
        if not {'地市', '区县', '标准区县'} <= set(headers):
            raise ValueError('地市清洗映射必须包含地市、区县、标准区县')
        for values in rows:
            row = dict(zip(headers, values))
            city = city_name(row.get('地市'))
            if city not in CITIES:
                raise ValueError(f'映射表包含非浙江地市：{city}')
            for key in ('区县', '标准区县'):
                alias = text(row.get(key))
                if alias:
                    mapping[alias].add(city)
                    mapping[alias.removesuffix('市').removesuffix('区').removesuffix('县')].add(city)
    finally:
        wb.close()
    return dict(mapping)


def resolve_city(original, county, aliases):
    known = city_name(original)
    if known in CITIES:
        return known, '标准地市'
    choices = []
    for value in (text(original), text(county)):
        candidates = set(aliases.get(value, ()))
        candidates.update(aliases.get(value.removesuffix('市').removesuffix('区').removesuffix('县'), ()))
        if candidates:
            choices.append(candidates)
    if choices:
        matches = set.intersection(*choices)
        if len(matches) == 1:
            return next(iter(matches)), '区县映射纠正'
    return None, '地市无法唯一纠正'


def validate_stock(stock):
    rows = stock['cities']
    if set(rows) != set(CITIES):
        raise ValueError('存量基数必须覆盖浙江11地市，不能把缺失地市按0处理')
    for city, row in rows.items():
        if (not row['products'] and row['stock'] != 0) or any(not isinstance(x, int) for x in row['products'].values()):
            raise ValueError(f'{city}存量基数必须提供逐业务整数数量')
        if sum(row['products'].values()) != row['stock'] or row['stock'] < 0:
            raise ValueError(f'{city}存量基数合计不符或为负')


def read_manual_stock(path, month):
    """读取地市、区县基数；总计/其他专线为汇总列，不能再次累加。"""
    from openpyxl import load_workbook
    path = Path(path)
    # 文件名必须声明年月，防止把本月人工结果误当成上月基数。
    numbers = re.findall(r'(20\d{2})[年-](\d{1,2})', path.name)
    if not numbers or not any(f'{y}-{int(m):02d}' == month for y, m in numbers):
        raise ValueError(f'存量文件名必须标明基数所属月份{month}')
    wb = load_workbook(path, read_only=True, data_only=True)
    cities, warnings = {}, []
    try:
        rows, row_offset, city_sheet_name = manual_city_rows(wb, month)
        headers = list(rows[1])
        total_col = next(i for i,h in enumerate(headers) if text(h)=='总计' or '存量专线数' in text(h))
        columns = [i for i, h in enumerate(headers) if i and i!=total_col and h is not None and text(h) != '其他专线' and not excluded(h)]
        for number, values in enumerate(rows[2:], 3+row_offset):
            city = city_name(values[0])
            if city not in CITIES:
                continue
            if city in cities:
                raise ValueError(f'地市重复：{city}')
            products = Counter()
            for i in columns:
                value = values[i]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
                    raise ValueError(f'{path.name} 地市第{number}行第{i+1}列缺少有效整数（公式需有缓存值）')
                products[product_name(headers[i])] += int(value)
                if value < 0:
                    warnings.append(dict(city=city, business=headers[i], quantity=value, row=number))
            total = sum(products.values())
            if not any(excluded(h) for h in headers if h) and values[total_col] != total:
                raise ValueError(f'{city}人工存量总计与产品合计不一致')
            cities[city] = dict(stock=total, products=dict(products), source_row=number)
        county_rows = raw_county_sheet(wb, month)
    finally:
        wb.close()
    stock = dict(month=month, cities=cities, county_source_rows=county_rows, source=dict(path=str(path.resolve()),
                 sha256=hashlib.sha256(path.read_bytes()).hexdigest(), sheet=city_sheet_name),
                 negative_product_records=warnings)
    validate_stock(stock)
    return stock


def stock_in_scope(stock):
    """基数与当月开拆使用相同业务范围，保留基数剔除依据。"""
    validate_stock(stock)
    cities, removed = {}, []
    for city, row in stock['cities'].items():
        products = {}
        for business, quantity in row['products'].items():
            if excluded(business):
                removed.append(dict(city=city, business=business, quantity=quantity))
            else:
                products[business] = quantity
        cities[city] = dict(row, products=products, stock=sum(products.values()))
    cleaned = dict(stock, cities=cities, excluded_product_records=removed)
    validate_stock(cleaned)
    return cleaned


def load_previous_stock(month, baseline_file=None):
    previous = previous_month(month)
    if baseline_file:
        return read_manual_stock(baseline_file, previous)
    year, number = map(int, previous.split('-'))
    with connect(None) as c:
        row = c.execute("SELECT a.metric_run_id,JSON_EXTRACT(a.result_json,'$.complaint_ratio.closing_stock') AS stock_json "
                        'FROM after_sales_complaint_audit a JOIN metric_run r ON a.metric_run_id=r.metric_run_id '
                        "WHERE a.report_month=? AND r.metric_code='after_sales_complaint_metrics' AND r.status='success' "
                        "AND r.period_start=? AND r.period_end=? AND JSON_UNQUOTE(JSON_EXTRACT(a.result_json,'$.complaint_ratio.rule_version'))=? "
                        'ORDER BY r.finished_at DESC,r.metric_run_id DESC LIMIT 1',
                        (previous, previous+'-01',f'{previous}-{calendar.monthrange(year,number)[1]:02d}',RULE_VERSION)).fetchone()
    if row:
        stock = json.loads(row['stock_json'])
        stock = dict(stock, source=dict(metric_run_id=row['metric_run_id'], month=previous))
        validate_stock(stock)
        return stock
    raise ValueError(f'缺少{previous}月11地市存量基数；首次计算请提供--line-stock-baseline 上月人工存量表')


def load_movements(month):
    start = month + '-01'
    last = f'{month}-{calendar.monthrange(*map(int, month.split("-")))[1]:02d}'
    with connect(None) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        c.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT')
        runs = covered_runs(c, 'orch_opening', start, last)
        rows = [dict(r) for r in c.execute('SELECT `订单号`,`订单结束时间`,`订单状态`,`业务分类`,`业务类型`,`订单类型`,`地市`,`区县名称`,`主题`,`业务接入标准地址` '
                  'FROM orch_opening WHERE `订单结束时间`>=? AND `订单结束时间`<DATE_ADD(?,INTERVAL 1 DAY) ORDER BY `订单号`', (start,last)).fetchall()]
    return rows, runs


def calculate_ratio(report, rows, baseline, aliases, source_runs=()):
    month = report['report_month']
    if baseline['month'] != previous_month(month):
        raise ValueError('必须使用紧邻上一个月的存量，禁止跨月借用')
    baseline = stock_in_scope(baseline)
    selected = report.get('city')
    scope = (selected,) if selected else CITIES
    moves = {c: {'开通': Counter(), '拆除': Counter()} for c in scope}
    quality, details, corrections, unresolved = Counter(), [], [], []
    seen = set()
    for row in rows:
        order = text(row.get('订单号'))
        if not order or order in seen:
            raise ValueError(f'编排订单号缺失或重复：{order}')
        seen.add(order)
        reason = ''
        ended = parse_time(row.get('订单结束时间'))
        if ended is None or ended.strftime('%Y-%m') != month:
            reason = '订单结束时间不在本月'
        elif text(row.get('订单状态')) != '已完成':
            reason = '非已完成'
        elif norm(row.get('业务分类')) != '集客专线（省内）':
            reason = '非集客专线（省内）'
        elif text(row.get('订单类型')) not in ('开通', '拆除'):
            reason = '非开通拆除'
        elif excluded(row.get('业务类型')):
            reason = '剔除指定业务类型'
        city, status = resolve_city(row.get('地市'), row.get('区县名称'), aliases)
        if selected and city != selected:
            continue
        item = dict(order_id=order, original_city=row.get('地市'), county=row.get('区县名称'),
                    city=city, city_status=status, business=row.get('业务类型'), order_type=row.get('订单类型'),
                    end_time=str(row.get('订单结束时间')), included=not reason, exclusion_reason=reason)
        if reason:
            quality[reason] += 1
        elif not city:
            unresolved.append(item)
        else:
            moves[city][row['订单类型']][product_name(row.get('业务类型'))] += 1
            quality['纳入' + row['订单类型']] += 1
            if status != '标准地市':
                corrections.append(item)
        details.append(item)
    if unresolved:
        raise ValueError('以下订单地市无法唯一纠正，拒绝发布不完整万投比：' + json.dumps(unresolved[:20], ensure_ascii=False))
    summary, closing = [], {}
    complaints = {r['city']: r['complaint_count'] for r in report['cities']}
    for city in scope:
        old = baseline['cities'][city]
        # 保留负数业务明细以便与人工表追溯，不强行清零；地市总存量不允许负数。
        products = dict(old['products'])
        for business in set(moves[city]['开通']) | set(moves[city]['拆除']):
            products[business] = products.get(business, 0) + moves[city]['开通'][business] - moves[city]['拆除'][business]
        total = sum(products.values())
        if total < 0:
            raise ValueError(f'{city}计算所得总存量为负，请核对上月基数和本月开拆')
        closing[city] = dict(stock=total, products=products)
        summary.append(dict(city=city, previous_stock=old['stock'], openings=sum(moves[city]['开通'].values()),
                            removals=sum(moves[city]['拆除'].values()), closing_stock=total,
                            complaint_count=complaints[city], complaints_per_10000=complaints[city] / total * 10000 if total else None))
    province = {key: sum(r[key] for r in summary) for key in ('previous_stock', 'openings', 'removals', 'closing_stock', 'complaint_count')}
    province['city'] = None
    province['complaints_per_10000'] = province['complaint_count'] / province['closing_stock'] * 10000 if province['closing_stock'] else None
    if selected:
        province = None
    else:
        assert province['complaint_count'] == report['province']['complaint_count']
    results = []
    for row in (summary if selected else [province, *summary]):
        dim = dict(month=month)
        if row['city']:
            dim['city'] = row['city']
        kind = 'city' if row['city'] else 'province'
        for field in ('previous_stock', 'openings', 'removals', 'closing_stock'):
            results.append(dict(metric_code='line_stock_' + field, dimension_type=kind, dimension=dim,
                                numerator=row[field], denominator=None, metric_value=row[field]))
        results.append(dict(metric_code='complaints_per_10000', dimension_type=kind, dimension=dim,
                            numerator=row['complaint_count'], denominator=row['closing_stock'], metric_value=row['complaints_per_10000']))
    return dict(rule_version=RULE_VERSION, province=province, cities=summary, baseline=baseline,
                closing_stock=dict(month=month, cities=closing), source_runs=list(source_runs),
                source_sha256=hashlib.sha256(json.dumps(rows, ensure_ascii=False, default=str, sort_keys=True).encode()).hexdigest(),
                quality=dict(quality), corrections=corrections, details=details, results=results,
                rules=dict(time_field='订单结束时间，自然月', status='已完成', category='集客专线（省内）',
                           order_types=['开通', '拆除'], excluded=list(EXCLUDED), count_basis='按唯一订单号计单数，不按专线编号去重',
                           unit='起/万条', formula='专线专网投诉工单数 / (上月存量 + 本月开通 - 本月拆除) * 10000'))


def attach_ratio(report, baseline_file=None, mapping_file=None, comparison_file=None, complaint_rows=None, *, baseline_snapshot=None, movements=None):
    month = report['report_month']
    rows, sources = movements if movements is not None else load_movements(month)
    if baseline_snapshot is None:
        baseline = load_previous_stock(month, baseline_file)
    else:
        if baseline_file or baseline_snapshot['month'] != previous_month(month):
            raise ValueError('存量快照月份或来源不符')
        validate_stock(baseline_snapshot)
        baseline = baseline_snapshot
    mapping_file = Path(mapping_file) if mapping_file else ROOT / 'metrics/terminal_recovery/区县信息汇总.xlsx'
    data = calculate_ratio(report, rows, baseline, aliases_from_file(mapping_file), sources)
    data['mapping_source'] = dict(path=str(mapping_file.resolve()), sha256=hashlib.sha256(mapping_file.read_bytes()).hexdigest())
    if complaint_rows is None:
        complaint_rows, _ = load_sources(month)
    county_map = CountyMap.from_file(mapping_file)
    calculate_counties(report, data, complaint_rows, rows, county_map)
    if comparison_file:
        manual = read_manual_stock(comparison_file, month)
        compare_counties(data, manual['county_source_rows'], county_map)
        comparison = []
        for row in data['cities']:
            city = row['city']
            calculated = data['closing_stock']['cities'][city]['products']
            expected = manual['cities'][city]['products']
            for business in sorted(set(calculated) | set(expected)):
                a, b = calculated.get(business, 0), expected.get(business, 0)
                comparison.append(dict(city=city, business=business, calculated=a, manual=b, difference=a-b))
        data['manual_comparison'] = dict(source=manual['source'], details=comparison,
            differences=[r for r in comparison if r['difference']],
            cities=[dict(city=r['city'], calculated=r['closing_stock'], manual=manual['cities'][r['city']]['stock'],
                         difference=r['closing_stock']-manual['cities'][r['city']]['stock']) for r in data['cities']],
            manual_province_stock=sum(r['stock'] for r in manual['cities'].values()))
    if report.get('city'):
        city = report['city']
        # 保留本市基数和拆分业务所需源行，不在审计中保存其他地市的快照。
        base = data['baseline']
        scoped = dict(month=base['month'], cities={city:base['cities'][city]}, source=base.get('source'))
        if base.get('county_business_stock'):
            scoped.update(business_stock_version=base.get('business_stock_version'),
                          county_business_stock={k:v for k,v in base['county_business_stock'].items() if v['city']==city})
        elif 'county_source_rows' in base:
            keys = {(r['original_county'],r.get('row')) for v in data['county_baseline'].values()
                    for r in v.get('source_rows', [])}
            scoped['county_source_rows'] = [r for r in base['county_source_rows']
                                            if (r['county'],r.get('source_row')) in keys]
        data['baseline'] = scoped
        if comparison_file:
            data['manual_comparison'].pop('manual_province_stock')
            comparison = data['county_manual_comparison']
            comparison['unmatched_manual'] = [r for r in comparison['unmatched_manual']
                                              if city_name(r['original_city']) == city]
    report['complaint_ratio'] = data
    report['source_runs'] = sorted(set(report['source_runs']) | set(sources))
    report['results'].extend(data['results'])
    return report


# 标准区县映射与统计

COUNTY_RULE_VERSION = 'standard_county_v1'


class CountyMap:
    def __init__(self, entries):
        self.index = defaultdict(set)
        self.standards = set()
        for city, alias, standard in entries:
            city, alias, standard = city_name(city), text(alias), text(standard)
            if city not in CITIES or not standard:
                raise ValueError('标准区县映射含无效地市或标准区县')
            self.standards.add((city, standard))
            for name in (alias, standard):
                if name and city_name(name) not in CITIES:
                    self.index[name].add((city, standard))
                    self.index[name.removesuffix('市').removesuffix('区').removesuffix('县')].add((city, standard))
        if not self.standards:
            raise ValueError('标准区县映射为空')

    @classmethod
    def from_file(cls, path):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = wb.active.values
            headers = list(next(rows))
            if not {'地市','区县','标准区县'} <= set(headers):
                raise ValueError('映射表必须包含地市、区县、标准区县')
            source = [dict(zip(headers, values)) for values in rows]
            return cls((r.get('地市'),r.get('区县'),r.get('标准区县')) for r in source)
        finally:
            wb.close()

    def candidates(self, value, city=None, keyword=False):
        value = text(value)
        found = set()
        if keyword:
            for alias, targets in self.index.items():
                # “开发”可能只是企业名称中的普通词，不能在主题/地址中据此猜区县。
                if len(alias) >= 2 and alias != '开发' and alias in value:
                    found.update(targets)
        else:
            found.update(self.index.get(value, ()))
            for suffix in ('新区','区','县','市'):
                if value.endswith(suffix):
                    found.update(self.index.get(value[:-len(suffix)], ()))
        if city in CITIES:
            found = {p for p in found if p[0] == city}
        return found

    def resolve(self, city, county, fallbacks=()):
        found = self.candidates(county, city)
        if len(found) == 1:
            return next(iter(found)), '区县直接映射'
        for field, value, keyword in fallbacks:
            found = self.candidates(value, city, keyword)
            if len(found) == 1:
                return next(iter(found)), field + ('关键词映射' if keyword else '映射')
        return None, '区县缺失、未匹配或歧义'


def manual_city_rows(wb, month):
    if '地市' in wb.sheetnames:
        return list(wb['地市'].values), 0, '地市'
    name = '存量专线数（地市）'
    if name not in wb.sheetnames:
        raise ValueError('人工表缺少地市页或存量专线数（地市）页')
    rows = list(wb[name].values)
    candidates = [i for i,row in enumerate(rows) if text(row[0])=='地市' and i>0
                  and f'{int(month[-2:])}月存量' in text(rows[i-1][0])]
    if not candidates:
        raise ValueError('人工表没有该月地市存量汇总区块')
    start = candidates[-1]
    end = next(i for i in range(start+1,len(rows)) if text(rows[i][0])=='总计')
    return [rows[start-1],*rows[start:end+1]], start-1, name


def raw_county_sheet(wb, month=None):
    """读取通常人工存量表的区县页，不读取或回写汇总公式。"""
    if '区县' in wb.sheetnames:
        values = list(wb['区县'].values)
        start = 1
    elif month and f'{int(month[-2:])}月区县存量' in wb.sheetnames:
        values = list(wb[f'{int(month[-2:])}月区县存量'].values)
        starts = [i for i,row in enumerate(values) if text(row[0])=='区县' and i>0
                  and f'{int(month[-2:])}月存量' in text(values[i-1][0])]
        if not starts:
            raise ValueError('人工明细表没有该月区县存量区块')
        start = starts[-1]
    else:
        raise ValueError('存量表缺少区县页；区县计算需要上月逐区县基数')
    headers = list(values[start])
    columns = [i for i,h in enumerate(headers) if i and h is not None and text(h) not in ('总计','其他专线')]
    output = []
    for number, row_values in enumerate(values[start+1:], start+2):
        name = text(row_values[0])
        if not name:
            continue
        if name == '总计':
            break
        products = {}
        for i in columns:
            value = row_values[i]
            if isinstance(value,bool) or not isinstance(value,(int,float)) or int(value) != value:
                raise ValueError(f'区县基数第{number}行第{i+1}列不是有效整数（公式需有缓存）')
            products[text(headers[i])] = int(value)
        output.append(dict(county=name, products=products, source_row=number))
    return output


def normalize_baseline(raw_rows, mapping):
    grouped, audit = {}, []
    for source in raw_rows:
        products = Counter()
        for business, count in source['products'].items():
            if isinstance(count,bool) or not isinstance(count,int):
                raise ValueError('区县基数数量必须为整数')
            if not excluded(business):
                products[product_name(business)] += count
        pair, reason = mapping.resolve(source.get('city'), source['county'])
        if pair is None:
            audit.append(dict(original_county=source['county'], original_city=source.get('city'),
                              stock=sum(products.values()), products=dict(products), source_row=source.get('source_row'), reason=reason))
            continue
        key = pair[0] + '|' + pair[1]
        item = grouped.setdefault(key, dict(city=pair[0], county=pair[1], products=Counter(), source_rows=[]))
        item['products'].update(products)
        item['source_rows'].append(dict(original_county=source['county'], row=source.get('source_row')))
    missing = mapping.standards - {(r['city'],r['county']) for r in grouped.values()}
    if missing:
        raise ValueError('上月标准区县基数缺失，不能按0补齐：' + str(sorted(missing)))
    for row in grouped.values():
        row['products'] = dict(row['products'])
        row['stock'] = sum(row['products'].values())
    return grouped, audit


def map_complaints(report, complaint_rows, mapping):
    complaint_index = {text(r.get('工单号')):r for r in complaint_rows}
    complaints, complaint_audit, unmatched_complaints = Counter(), [], []
    for detail in report['details']:
        if not detail['in_scope']:
            continue
        source = complaint_index[detail['order_id']]
        if detail.get('original_city', detail['city']) != detail['city']:
            address = detail['fault_location']
            if detail['a_city'] and detail['z_city']:
                parts = ENDPOINT.split(address)
                address = next(v for k,v in zip(parts[1::2],parts[2::2]) if detail[k.lower()+'_city'] == detail['city'])
            pair, reason = mapping.resolve(detail['city'], None, (('故障地点',address,True),))
        else:
            pair, reason = mapping.resolve(detail['city'],source.get('所属区县'),(('工单主题',source.get('工单主题'),True),))
        item = dict(order_id=detail['order_id'], city=detail['city'], original_county=source.get('所属区县'),
                    county=pair[1] if pair else None,mapping_reason=reason)
        complaint_audit.append(item)
        if pair:
            complaints[pair[0]+'|'+pair[1]] += 1
        else:
            unmatched_complaints.append(item)
    return complaints, complaint_audit, unmatched_complaints


def calculate_counties(report, ratio, complaint_rows, movement_rows, mapping, baseline_raw=None):
    baseline = ratio['baseline']
    if baseline_raw is None:
        baseline_raw = baseline.get('county_source_rows')
    if baseline_raw is not None:
        previous, base_audit = normalize_baseline(baseline_raw, mapping)
    else:
        previous = baseline.get('counties')
        base_audit = baseline.get('county_unmatched_baseline', [])
        if not previous or baseline.get('county_rule_version') != COUNTY_RULE_VERSION:
            raise ValueError('上月成功存量结果没有标准区县基数；请提供含区县页的上月人工存量表或先重算上月')
        if {(r['city'],r['county']) for r in previous.values()} != mapping.standards:
            raise ValueError('历史区县基数与当前映射范围不一致，请核对映射版本')
    if report.get('city'):
        previous = {k:v for k,v in previous.items() if v['city']==report['city']}
        base_audit = [r for r in base_audit if city_name(r.get('original_city'))==report['city']]
    moves = {key: {'开通':Counter(),'拆除':Counter()} for key in previous}
    movement_index = {text(r.get('订单号')):r for r in movement_rows}
    unmatched_moves, movement_audit = [], []
    for detail in ratio['details']:
        if not detail['included']:
            continue
        source = movement_index[detail['order_id']]
        city = detail['city']
        pair, reason = mapping.resolve(city, source.get('区县名称'), (
            ('原地市', source.get('地市') if city_name(source.get('地市')) not in CITIES else None, False),
            ('业务接入标准地址', source.get('业务接入标准地址'), True), ('主题',source.get('主题'),True)))
        item = dict(order_id=detail['order_id'], original_city=source.get('地市'), original_county=source.get('区县名称'),
                    city=city, county=pair[1] if pair else None, order_type=source['订单类型'],business=source['业务类型'], mapping_reason=reason)
        movement_audit.append(item)
        if pair:
            moves[pair[0]+'|'+pair[1]][source['订单类型']][product_name(source['业务类型'])] += 1
        else:
            unmatched_moves.append(item)
    complaints, complaint_audit, unmatched_complaints = map_complaints(report, complaint_rows, mapping)
    summaries, closing, results = [], {}, []
    unmatched_complaint_cities = Counter(r['city'] for r in unmatched_complaints)
    unmatched_movement_cities = Counter(r['city'] for r in unmatched_moves)
    for key, old in sorted(previous.items()):
        products = {b:n for b,n in old['products'].items() if not excluded(b)}
        for b in set(moves[key]['开通'])|set(moves[key]['拆除']):
            products[b] = products.get(b,0)+moves[key]['开通'][b]-moves[key]['拆除'][b]
        stock = sum(products.values())
        summary = dict(city=old['city'],county=old['county'],previous_stock=sum(n for b,n in old['products'].items() if not excluded(b)),
                       openings=sum(moves[key]['开通'].values()),removals=sum(moves[key]['拆除'].values()),
                       closing_stock=stock,complaint_count=complaints[key],complaints_per_10000=complaints[key]/stock*10000 if stock>0 else None,
                       complaint_mapping_complete=not unmatched_complaint_cities[old['city']],
                       movement_mapping_complete=not unmatched_movement_cities[old['city']],
                       quality_status='待核对' if unmatched_complaint_cities[old['city']] or unmatched_movement_cities[old['city']] else '映射完整')
        summaries.append(summary)
        closing[key] = dict(city=old['city'],county=old['county'],stock=stock,products=products)
        dim = dict(month=report['report_month'],city=old['city'],county=old['county'])
        for field in ('previous_stock','openings','removals','closing_stock'):
            results.append(dict(metric_code='line_stock_'+field,dimension_type='county',dimension=dim,numerator=summary[field],denominator=None,metric_value=summary[field]))
        results.append(dict(metric_code='complaint_count',dimension_type='county',dimension=dim,numerator=complaints[key],denominator=None,metric_value=complaints[key]))
        results.append(dict(metric_code='complaints_per_10000',dimension_type='county',dimension=dim,numerator=complaints[key],denominator=stock,metric_value=summary['complaints_per_10000']))
    reconciliation = []
    for city_row in ratio['cities']:
        city = city_row['city'];child = [r for r in summaries if r['city']==city]
        for field in ('previous_stock','openings','removals','closing_stock','complaint_count'):
            amount = sum(r[field] for r in child)
            reconciliation.append(dict(city=city,field=field,city_value=city_row[field],county_sum=amount,difference=city_row[field]-amount))
    ratio.update(county_rule_version=COUNTY_RULE_VERSION,counties=summaries,
        county_baseline=previous,county_unmatched_baseline=base_audit,
        county_movement_audit=movement_audit,county_complaint_audit=complaint_audit,
        county_unmatched_movements=unmatched_moves,county_unmatched_complaints=unmatched_complaints,
        county_city_reconciliation=reconciliation,
        county_quality=dict(county_count=len(summaries),unmatched_movement_count=len(unmatched_moves),
                            unmatched_complaint_count=len(unmatched_complaints),matched_complaints=sum(complaints.values()),
                            complaint_scope_complete=not unmatched_complaints,stock_scope_complete=not unmatched_moves and not base_audit),
        county_note='仅标准区县；未匹配记录保留在地市/全省及独立审计，不分摊。区县万投比使用可归属投诉数；未匹配投诉存在时视为不完整口径。')
    ratio['closing_stock'].update(counties=closing,county_rule_version=COUNTY_RULE_VERSION,county_unmatched_baseline=base_audit)
    ratio['results'].extend(results)
    return ratio


def compare_counties(ratio, manual_raw, mapping):
    manual, unmatched = normalize_baseline(manual_raw,mapping)
    checks, products = [], []
    for row in ratio['counties']:
        key = row['city']+'|'+row['county'];expected=manual[key]
        checks.append(dict(city=row['city'],county=row['county'],calculated=row['closing_stock'],manual=expected['stock'],difference=row['closing_stock']-expected['stock']))
        actual = ratio['closing_stock']['counties'][key]['products']
        for b in sorted(set(actual)|set(expected['products'])):
            a,n=actual.get(b,0),expected['products'].get(b,0)
            products.append(dict(city=row['city'],county=row['county'],business=b,calculated=a,manual=n,difference=a-n))
    ratio['county_manual_comparison'] = dict(counties=checks,products=products,
        differences=[r for r in checks if r['difference']],product_differences=[r for r in products if r['difference']],
        unmatched_manual=unmatched,note='人工表只有存量，能核对分母；没有人工区县投诉数或万投比，不能声称已核对分子和比率。')


# 分业务存量结果保存

CITY_COLUMNS = ('语音专线','互联网专线','MPLS-VPN专线','传输专线','视频监控','专用业务GPRS',
    'WLAN专线','集团短彩信','呼叫中心外包','呼叫中心直联','BGP专线','政企云专线','边缘云/三方云专线',
    '智能组网云端口','智能组网专线','云组网专线','SRV6-VPN','总部SD-WAN','国铁固话','语音专线-融合云PBX','总计','其他专线')
COUNTY_COLUMNS = ('语音专线','互联网专线','MPLS-VPN专线','电路出租','视频监控','专用业务GPRS',
    'WLAN专线','集团短彩信','呼叫中心外包','呼叫中心直联','BGP专线','政企云专线','边缘云/三方云专线',
    '智能组网云端口','智能组网专线','云组网专线','SRV6-VPN','行业视频MV专线','总部SD-WAN','国铁固话','语音专线-融合云PBX','总计')
CITY_ORDER = ('杭州','湖州','嘉兴','金华','丽水','宁波','衢州','绍兴','台州','温州','舟山')
BUSINESS_VERSION = 'line_stock_business_columns_v1'


def business_key(name):
    name = norm(name)
    return '传输专线' if name == '电路出租' else name


def normalized_products(products):
    result = Counter()
    for name, quantity in products.items():
        if isinstance(quantity,bool) or not isinstance(quantity,int):
            raise ValueError('存量业务数量必须为整数')
        if not excluded(name):
            result[business_key(name)] += quantity
    return dict(result)


def split_county_products(ratio):
    """旧合计不可逆；从原始上月基数和已匹配开拆恢复视频/MV的独立数量。"""
    previous = ratio['baseline'].get('county_business_stock')
    if previous:
        if ratio['baseline'].get('business_stock_version') != BUSINESS_VERSION:
            raise ValueError('上月业务存量版本不一致')
        stock = {k: dict(v,products=normalized_products(v['products'])) for k,v in previous.items()}
    else:
        raw = ratio['baseline'].get('county_source_rows')
        if raw is None:
            raise ValueError('上月区县业务明细已合并，无法反推行业视频MV；请提供上月原始区县存量基数或先重算上月')
        by_source = {}
        for key, row in ratio['county_baseline'].items():
            for source in row.get('source_rows',[]):
                identifier = (source['original_county'],source.get('row'))
                if identifier in by_source and by_source[identifier] != key:
                    raise ValueError('同一基数源行映射到多个区县')
                by_source[identifier] = key
        stock = {k:dict(city=v['city'],county=v['county'],products={},display_order=min(
                 (x.get('row') or 100000 for x in v.get('source_rows',[])),default=100000))
                 for k,v in ratio['county_baseline'].items()}
        for row in raw:
            key = by_source.get((row['county'],row.get('source_row')))
            if key is None:
                continue
            products = stock[key]['products']
            for business,quantity in normalized_products(row['products']).items():
                products[business] = products.get(business,0)+quantity
    expected = ratio['closing_stock']['counties']
    if set(stock) != set(expected):
        raise ValueError('区县业务基数未完整覆盖本次标准区县')
    for row in ratio['county_movement_audit']:
        if row['county'] is None:
            continue
        if excluded(row['business']):
            raise ValueError('已剔除业务混入区县开拆审计')
        key = row['city']+'|'+row['county']
        business = business_key(row['business'])
        products = stock[key]['products']
        products[business] = products.get(business,0)+(1 if row['order_type']=='开通' else -1)
    for key,row in stock.items():
        row['stock'] = sum(row['products'].values())
        if row['stock'] != expected[key]['stock']:
            raise ValueError(f'{key}逐业务存量与既有区县合计不符')
        # 除视频/MV的展示拆分外，必须与原口径逐业务完全一致。
        folded = dict(row['products'])
        folded['视频监控'] = folded.get('视频监控',0)+folded.pop('行业视频mv专线',0)
        old = normalized_products(expected[key]['products'])
        if any(folded.get(b,0)!=old.get(b,0) for b in set(folded)|set(old)):
            raise ValueError(f'{key}业务拆分改变了既有业务数量')
    return stock


def wide_row(region, products, columns, total, **metadata):
    products = normalized_products(products)
    allowed = {business_key(c) for c in columns if c not in ('总计','其他专线')}
    unknown = {b:n for b,n in products.items() if b not in allowed and n}
    if unknown:
        raise ValueError('业务不在存量结果表列中，需先维护分类：'+str(unknown))
    result = dict(地区=region, **metadata)
    for column in columns:
        if column not in ('总计','其他专线'):
            result[column] = products.get(business_key(column),0)
    result['总计'] = sum(result[c] for c in columns if c not in ('总计','其他专线'))
    if result['总计'] != total:
        raise ValueError(f'{region}宽表总计与计算结果不符')
    if '其他专线' in columns:
        # 对应附件地市表SUM(G:U)，是派生汇总列，不重复计入总计。
        result['其他专线'] = sum(result[c] for c in columns[5:] if c not in ('总计','其他专线'))
    return result


def prepare_stock_tables(report):
    ratio = report['complaint_ratio']
    split = split_county_products(ratio)
    ratio['closing_stock']['county_business_stock'] = split
    ratio['closing_stock']['business_stock_version'] = BUSINESS_VERSION
    city_rows = []
    for i,city in enumerate(CITY_ORDER,1):
        if report.get('city') and city != report['city']:
            continue
        row = ratio['closing_stock']['cities'][city]
        city_rows.append(wide_row(city,row['products'],CITY_COLUMNS,row['stock'],row_type='city',display_order=i,quality_status='已计算'))
    city_total = {c:sum(r[c] for r in city_rows) for c in CITY_COLUMNS}
    if not report.get('city'):
        city_rows.append(dict(地区='总计',row_type='total',display_order=1000000,quality_status='已计算',**city_total))
        if city_total['总计'] != ratio['province']['closing_stock']:
            raise ValueError('全省存量合计不符')
    quality = {(r['city'],r['county']):r.get('quality_status','待核对') for r in ratio['counties']}
    county_rows = []
    for key,row in sorted(split.items(),key=lambda p:(p[1]['display_order'],p[0])):
        county_rows.append(wide_row(row['county'],row['products'],COUNTY_COLUMNS,row['stock'],
            地市=row['city'],row_type='county',display_order=row['display_order'],quality_status=quality[(row['city'],row['county'])]))
    county_total = {c:sum(r[c] for r in county_rows) for c in COUNTY_COLUMNS}
    if not report.get('city'):
        county_rows.append(dict(地区='总计',地市='',row_type='total',display_order=1000000,
                           quality_status='待核对' if any(r['quality_status']=='待核对' for r in county_rows) else '已计算',**county_total))
    ratio['business_stock_database'] = dict(version=BUSINESS_VERSION,city_table='result_after_sales_line_stock_city',
        county_table='result_after_sales_line_stock_county',
        note='地市视频监控含行业视频MV；区县行业视频MV单列。总计包含融合云PBX；其他专线不重复计总计。区县只含标准区县，未归属记录留审计。')
    return city_rows,county_rows


def schema_sql():
    statements = []
    for scope,columns in (('city',CITY_COLUMNS),('county',COUNTY_COLUMNS)):
        extra = '`地市` VARCHAR(32) NOT NULL,' if scope=='county' else ''
        business = ',\n  '.join(f'`{c}` BIGINT NOT NULL' for c in columns)
        statements.append(f'''CREATE TABLE IF NOT EXISTS result_after_sales_line_stock_{scope} (
  metric_run_id VARCHAR(80) NOT NULL,
  report_month CHAR(7) NOT NULL,
  `地区` VARCHAR(64) NOT NULL,
  {extra}
  {business},
  row_type VARCHAR(16) NOT NULL,
  display_order INT NOT NULL,
  quality_status VARCHAR(32) NOT NULL,
  PRIMARY KEY (metric_run_id,`地区`{',`地市`' if scope=='county' else ''}),
  KEY idx_stock_{scope}_month (report_month),
  FOREIGN KEY (metric_run_id) REFERENCES metric_run(metric_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;''')
    return '\n\n'.join(statements)+'\n'


def insert_stock_tables(connection, run_id, month, tables):
    for scope,columns,rows in (('city',CITY_COLUMNS,tables[0]),('county',COUNTY_COLUMNS,tables[1])):
        keys = ['地区']+(['地市'] if scope=='county' else [])+list(columns)+['row_type','display_order','quality_status']
        names = ','.join('`'+k+'`' for k in ['metric_run_id','report_month',*keys])
        params = ','.join('?' for _ in range(len(keys)+2))
        connection.executemany(f'INSERT INTO result_after_sales_line_stock_{scope} ({names}) VALUES ({params})',
            [(run_id,month,*[row[k] for k in keys]) for row in rows])


# 文件导出与统一运行入口

HEADER_LABELS = dict(fault_location='故障地点', a_city='A端地市', z_city='Z端地市', city_review='地市待复核', reason_source='原因判定字段', city='地市', level='保障等级', complaint_count='投诉工单数',
    valid_duration_count='有效时长工单数', total_duration_hours='处理时长合计（小时）', average_hours='平均处理时长（小时）',
    standard_hours='SLA标准时长（小时）', sla_evaluated_count='SLA可评估工单数', sla_exceeded_count='SLA超时工单数',
    category='原因分类', count='工单数', share='占比', order_id='工单号', original_level='原保障等级',
    entry_time='派单时间（录入时间）', closing_time='结单时间', completion_advice='完成建议',
    in_scope='纳入统计', exclusion_reason='剔除原因', duration_hours='处理时长（小时）', duration_status='时长状态',
    sla_exceeded='是否SLA超时', excess_hours='超过SLA时长（小时）', reason_category='原因分类',
    matched_categories='全部命中分类', matched_keywords='命中关键词',
    previous_stock='上月月末存量', openings='本月已完成开通', removals='本月已完成拆除',
    closing_stock='本月月末存量', complaints_per_10000='万投比（起/万条）',
    original_city='原始地市', county='区县', original_county='原始区县', mapping_reason='区县映射依据', city_status='地市清洗依据', business='业务类型',
    order_type='订单类型', end_time='订单结束时间', included='纳入开拆统计',
    calculated='计算存量', manual='人工存量', difference='计算减人工')
HEADER_LABELS.update(complaint_mapping_complete='本市投诉区县映射完整',
                     movement_mapping_complete='本市开拆区县映射完整', quality_status='结果质量状态')


def export_excel(report, path):
    from openpyxl import Workbook
    wb = Workbook(write_only=True)
    overview = report['cities'] if report.get('city') else [report['province'], *report['cities']]
    tables = [('地市汇总' if report.get('city') else '全省地市汇总', overview), ('等级汇总', report['levels']),
              ('地市等级汇总', report['city_levels']), ('原因分类汇总', report['reasons']),
              ('SLA超时明细', [row for row in report['details'] if row['sla_exceeded']]),
              ('逐单计算明细', report['details']),
              ('异常及未匹配', [row for row in report['details'] if not row['in_scope'] or row['duration_status'] != '有效'
                                or row['level'] not in SLA_HOURS or row['reason_category'] == '未匹配' or len(row['matched_categories']) > 1])]
    changes = [r for r in report['details'] if r['city_review'] or r['city_status'] != '所属地市']
    if changes:
        tables.append(('投诉地市修正及复核', changes))
    if report.get('custom_period'):
        tables.extend([('标准区县投诉量', report['counties']), ('区县投诉映射明细', report['county_complaint_audit'])])
    ratio = report.get('complaint_ratio')
    if ratio:
        tables.extend([('万投比及存量递推', ratio['cities'] if report.get('city') else [ratio['province'], *ratio['cities']]),
                       ('开拆取数及筛选明细', ratio['details']), ('地市纠正记录', ratio['corrections'])])
        if ratio.get('manual_comparison'):
            tables.append(('人工存量逐业务比对', ratio['manual_comparison']['details']))
        if ratio.get('counties'):
            tables.extend([('标准区县存量及万投比',ratio['counties']),
                           ('区县开拆映射明细',ratio['county_movement_audit']),
                           ('区县投诉映射明细',ratio['county_complaint_audit']),
                           ('区县与地市差额',ratio['county_city_reconciliation']),
                           ('区县未匹配开拆',ratio['county_unmatched_movements']),
                           ('区县未匹配投诉',ratio['county_unmatched_complaints'])])
        if ratio.get('county_manual_comparison'):
            tables.append(('人工区县存量比对',ratio['county_manual_comparison']['counties']))
            tables.append(('人工区县逐产品比对',ratio['county_manual_comparison']['products']))
    for name, rows in tables:
        ws = wb.create_sheet(name)
        if not rows:
            ws.append(['无记录'])
            continue
        headers = list(rows[0])
        ws.append([HEADER_LABELS.get(key, key) for key in headers])
        for row in rows:
            ws.append([json.dumps(row[key], ensure_ascii=False) if isinstance(row[key], (list, dict)) else row[key] for key in headers])
    wb.save(path)


def custom_counts(report, rows, mapping_file):
    mapping = CountyMap.from_file(Path(mapping_file) if mapping_file else ROOT / 'metrics/terminal_recovery/区县信息汇总.xlsx')
    counts, audit, unmatched = map_complaints(report, rows, mapping)
    report.update(complaint_ratio=None, county_complaint_audit=audit, counties=[])
    report['quality']['区县未匹配'] = len(unmatched)
    for city, county in sorted(mapping.standards):
        if report['city'] and city != report['city']:
            continue
        n = counts[city+'|'+county]
        report['counties'].append(dict(city=city, county=county, complaint_count=n))
        report['results'].append(result('complaint_count', 'county', dict(city=city, county=county), n))
    for kind, items in [('province', [report['province']] if report['province'] else []),
                        ('city', report['cities']), ('county', report['counties'])]:
        for row in items:
            row.update(complaints_per_10000=None, closing_stock=None)
            dim = {key:row[key] for key in ('city','county') if row.get(key)}
            report['results'].append(dict(metric_code='complaints_per_10000', dimension_type=kind,
                                          dimension=dim, numerator=row['complaint_count'],
                                          denominator=None, metric_value=None))


def run(month=None, mode='both', output_dir=None, line_stock_baseline=None,
        line_stock_compare=None, city_mapping=None, city_reviews=None, *,
        start_date=None, end_date=None, source='database', source_dir=None, city=None):
    if source not in ('database', 'file') or mode not in ('file','database','both'):
        raise ValueError('无效的 --source 或 --mode')
    if source_dir is not None and source != 'file':
        raise ValueError('--source-dir 仅适用于 --source file')
    if city is not None:
        city = city_name(city)
        if city not in CITIES:
            raise ValueError('--city 必须为浙江11地市之一')
    period = None
    if month is not None:
        if start_date is not None or end_date is not None:
            raise ValueError('--month 与 --start-date、--end-date 互斥')
        start, end = bounds(month)
    else:
        if not start_date or not end_date:
            raise ValueError('请指定 --month 或同时指定 --start-date 和 --end-date')
        start, end = date.fromisoformat(start_date).isoformat(), date.fromisoformat(end_date).isoformat()
        if (start, end) != (start_date, end_date) or start > end:
            raise ValueError('日期应为 YYYY-MM-DD，开始日期不能晚于结束日期')
        if line_stock_baseline or line_stock_compare:
            raise ValueError('自定义周期不使用存量参数')
        period = (start, end)
        month = end[:7]  # 仅用作审计表的月份索引，实际周期由 metric_run 记录
    if source == 'file':
        rows, sources = file_rows('eoms_complaint', start, end, source_dir)
    else:
        rows, sources = load_sources(month, period) if period else load_sources(month)
    report = calculate(rows, month, sources, city_reviews, period=period, city=city)
    report['source'] = source
    if period:
        custom_counts(report, rows, city_mapping)
    else:
        movements = file_rows('orch_opening', start, end, source_dir) if source == 'file' else None
        attach_ratio(report, line_stock_baseline, city_mapping, line_stock_compare,
                     complaint_rows=rows, movements=movements)
    report['source_snapshot_sha256'] = hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    report['metric_run_id'] = save_report(report) if mode in ('database', 'both') else None
    if mode in ('file', 'both'):
        directory = Path(output_dir) if output_dir else ROOT / 'outputs/after_sales_complaint'
        directory.mkdir(parents=True, exist_ok=True)
        label = f'{start}_{end}' if period else month
        if city:
            label += '_' + city
        path = directory / f'售后投诉处理情况_{label}.json'
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        export_excel(report, path.with_suffix('.xlsx'))
        report['output_file'] = str(path.resolve())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', help='自然月 YYYY-MM，计算存量和万投比')
    parser.add_argument('--start-date', help='自定义开始日期 YYYY-MM-DD，跳过万投比')
    parser.add_argument('--end-date', help='自定义结束日期 YYYY-MM-DD（含当天）')
    parser.add_argument('--source', choices=('database','file'), default='database', help='原始工单来源')
    parser.add_argument('--source-dir', type=Path, help='取数时的 --output-dir，仅用于 file 来源')
    parser.add_argument('--city', help='按核验后的地市计算，例如杭州或杭州市')
    parser.add_argument('--mode', choices=('file', 'database', 'both'), default='both')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--line-stock-baseline', type=Path, help='首次计算的上月11地市人工存量表')
    parser.add_argument('--line-stock-compare', type=Path, help='本月人工存量表，仅用于比对，不参与计算')
    parser.add_argument('--city-mapping', type=Path, help='默认使用项目已有区县信息汇总表')
    parser.add_argument('--review-city', nargs=2, action='append', default=[], metavar=('工单号','地市'), help='指定跨市工单复核后的地市，可重复')
    args = parser.parse_args()
    if len(dict(args.review_city)) != len(args.review_city):
        parser.error('复核工单号不能重复')
    options = {k:v for k,v in vars(args).items() if k in ('city','source_dir','start_date','end_date') and v is not None}
    if args.source != 'database':
        options['source'] = args.source
    if args.review_city:
        options['city_reviews'] = dict(args.review_city)
    try:
        report = run(args.month, args.mode, args.output_dir, line_stock_baseline=args.line_stock_baseline,
                     line_stock_compare=args.line_stock_compare, city_mapping=args.city_mapping, **options)
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    summary_key = 'cities' if args.city else 'province'
    print(json.dumps({key: report.get(key) for key in ('metric_run_id', 'output_file', summary_key, 'quality')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
