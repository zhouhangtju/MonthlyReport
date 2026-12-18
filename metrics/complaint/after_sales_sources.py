"""按采集脚本的文件名选择覆盖统计周期的原始工单。"""
from datetime import date, datetime, timedelta
from pathlib import Path
import re

from metrics.installation.common import parse_time, text
from storage.importer import iter_rows, read_headers, _db_value

RAW = Path(__file__).resolve().parents[2] / 'data/raw'


def source_files(folder, pattern, start, end):
    candidates = []
    for path in folder.glob('*.xlsx'):
        match = re.fullmatch(pattern, path.name)
        if match:
            left, right = (datetime.strptime(d.replace('-', ''), '%Y%m%d').date()
                           for d in match.groups())
            candidates.append((left, right, path))
    cursor, last = (datetime.strptime(d, '%Y-%m-%d').date() for d in (start, end))
    while cursor <= last:
        # 优先本期同名文件，支持编排系统默认按三天分片及跨月文件。
        choices = [(a, b, p) for a, b, p in candidates if a <= cursor <= b]
        if not choices:
            raise FileNotFoundError(f'{folder} 缺少覆盖 {cursor} 的原始文件')
        _, until, path = max(choices, key=lambda x: (x[0] == cursor and x[1] == last,
                                                      x[1], x[0]))
        yield path, cursor.isoformat(), min(until, last).isoformat()
        cursor = until + timedelta(days=1)


def file_rows(dataset, start, end, source_dir, *, repeat=False):
    if dataset == 'eoms_complaint':
        platform, pattern = 'eoms', r'投诉工单_原始数据_(\d{8})-(\d{8})\.xlsx'
        key, field = '工单号', '派单时间'
        required = {'所属地市', '业务类别', '客服流水号', '结单时间', '业务保障等级', '完成建议'}
        if repeat:
            required = {'所属地市','业务类别','客服流水号','工单状态','工单主题','计费号码','手机号码',
                        '投诉内容','退单原因','最后处理班组'}
    elif dataset == 'orch_opening':
        platform, pattern = 'orchestration', r'专线工单_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.xlsx'
        key, field = '订单号', '订单结束时间'
        required = {'业务分类', '业务类型', '订单状态', '订单类型', '地市', '区县名称'}
    else:
        raise ValueError(dataset)
    folder = (Path(source_dir) if source_dir else RAW / platform) / dataset
    records, paths = {}, []
    for path, left, right in source_files(folder, pattern, start, end):
        missing = (required | {key, field}) - set(read_headers(path, dataset))
        if missing:
            raise ValueError(f'{path} 缺少字段 {sorted(missing)}')
        paths.append(str(path.resolve()))
        for raw in iter_rows(path, dataset):
            stamp = parse_time(raw.get(field))
            if not stamp or not left <= stamp.date().isoformat() <= right:
                continue
            row = {k: _db_value(v) for k, v in raw.items()}
            order = text(row[key])
            if not order or (order in records and records[order] != row):
                raise ValueError(f'{path} {key}为空或重复冲突：{order}')
            records[order] = row
    return [records[k] for k in sorted(records)], paths


def covered_runs(c, dataset, start, last):
    runs = c.execute("SELECT run_id,period_start,period_end FROM etl_run WHERE dataset_code=? AND status='success' AND rows_failed=0 "
                     'AND period_end>=? AND period_start<=? AND NOT EXISTS '
                     '(SELECT 1 FROM data_retention_purge p WHERE p.dataset_code=etl_run.dataset_code '
                     'AND p.purged_at>=etl_run.started_at AND p.period_end>=etl_run.period_start AND p.period_start<=etl_run.period_end)', (dataset,start,last)).fetchall()
    cursor = date.fromisoformat(start)
    for r in sorted(runs, key=lambda r: str(r['period_start'])):
        a, b = date.fromisoformat(str(r['period_start'])[:10]), date.fromisoformat(str(r['period_end'])[:10])
        if a > cursor:
            break
        cursor = max(cursor, b + timedelta(days=1))
    if cursor <= date.fromisoformat(last):
        if dataset == 'orch_opening':
            raise ValueError(f'{start[:7]}编排专线工单缺少完整月份成功取数记录，不能按已有部分数据计算')
        raise ValueError(f'{dataset} 缺少 {start} 至 {last} 的完整成功取数记录，不能按已有部分数据计算')
    return [r['run_id'] for r in runs]


def complaint_period(connection, start, end):
    sources = covered_runs(connection, 'eoms_complaint', start, end)
    rows = connection.execute(
        'SELECT * FROM eoms_complaint WHERE `派单时间`>=? AND `派单时间`<DATE_ADD(?,INTERVAL 1 DAY) ORDER BY `工单号`',
        (start, end)).fetchall()
    return [dict(row) for row in rows], sorted(sources)
