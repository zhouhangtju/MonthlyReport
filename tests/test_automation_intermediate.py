import csv
import importlib.util
import json
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from metrics.opening.automation_intermediate import (
    ASSET_STAGES, COLUMNS, OPENING, REMOVAL, aggregate, asset_handler, automatic,
    build, excluded_fields, is_move_order, load_assets, stage_participates, timestamp,
    apply_asset_path_rules, pending_asset_stages,
    aggregate_stop_resume,
)
from metrics.opening.process_log_backfill import (
    backfill, latest_updaters, parse_cookie, NoDataFound, resolve_log_fills, _find_order_id,
)


class AutomationIntermediateTests(unittest.TestCase):
    def test_stop_resume_uses_only_four_valid_stages_and_excludes_moves(self):
        stop = dict.fromkeys(COLUMNS, '/')
        stop.update(订单状态='已完成', 业务类型='互联网专线', 订单类型='变更', 调整类型='停机',
                    地市='杭州市', 受理人='系统自动', 资源查询受理人='人工甲', 报结人='自动处理1')
        resume = dict(stop, 调整类型='复机', 地市='湖州市', 受理人='/', 资源查询受理人=None,
                      配置激活处理人='系统自动', 报结人='系统管理员')
        stop.update(dict.fromkeys(ASSET_STAGES, '系统自动'))
        ignored = [dict(stop, 调整类型=kind) for kind in ('移机', '内部移机', '部分移机')]
        ignored += [dict(stop, 订单状态='处理中'), dict(stop, 业务类型='MPLS-VPN专线')]
        rows = aggregate_stop_resume([stop, resume, *ignored], '2026-09', 'internet')
        overall = next(r for r in rows if r['dimension_type'] == 'month_all_stages')
        self.assertEqual((overall['numerator'], overall['denominator'], overall['metric_value']), (3, 5, .6))
        self.assertEqual([r['dimension']['stage'] for r in rows if r['dimension_type'] == 'month_stage'],
                         ['受理', '资源查询', '配置激活', '报结'])
        lake = next(r for r in rows if r['metric_code'] == 'internet_stop_resume_activation_rate'
                    and r['dimension']['city'] == '湖州市')
        self.assertEqual((lake['numerator'], lake['denominator']), (1, 1))
        empty = next(r for r in aggregate_stop_resume([], '2026-09', 'transmission')
                     if r['dimension_type'] == 'month_all_stages')
        self.assertIsNone(empty['metric_value'])

    def test_missing_stage_is_slash_but_blank_handler_and_technical_error_are_not_no_data(self):
        response = {'data': [{'taskDisplayName': '资源反馈', 'updateDate': '2026-09-01 10:00:00', 'updater': ''}]}
        filled, reasons = resolve_log_fills(response, ['组网方案', '资源反馈'])
        self.assertEqual(filled, {'组网方案': '/'})
        self.assertIn('组网方案', reasons)
        with patch('metrics.opening.process_log_backfill._get_data', return_value={'total': 0}):
            with self.assertRaises(NoDataFound):
                _find_order_id(None, 'A')
        with patch('metrics.opening.process_log_backfill._get_data', side_effect=RuntimeError('HTTP 401')):
            with self.assertRaises(RuntimeError) as error:
                _find_order_id(None, 'A')
            self.assertNotIsInstance(error.exception, NoDataFound)

    def test_process_log_latest_update_and_first_row_on_tie(self):
        response = {'data': [
            {'taskDisplayName': '资源反馈', 'updateDate': '2026-09-03 10:00:00', 'updater': '系统自动'},
            {'taskDisplayName': '资源反馈', 'updateDate': '2026-09-05 10:00:00', 'updater': '人工甲'},
            {'taskDisplayName': '资源反馈', 'updateDate': '2026-09-05 10:00:00', 'updater': '人工乙'},
            {'taskDisplayName': '组网方案', 'updateDate': '2026-09-02 10:00:00', 'updater': '自动处理1'},
        ]}
        result = latest_updaters(response)
        self.assertEqual(result['资源反馈'], '人工甲')
        self.assertEqual(result['组网方案'], '自动处理1')
        self.assertIsNone(result['归档审核'])
        self.assertIsNone(result['组织资源释放'])

    def test_process_log_cookie_is_validated_without_echoing_value(self):
        self.assertEqual(parse_cookie('Cookie: irm-frontend-process-enterprise-token=abc123; other=x'), 'abc123')
        with self.assertRaises(ValueError):
            parse_cookie('')

    def test_latest_time_not_csv_order_and_tie_last_row(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'asset.csv'
            with path.open('w', encoding='utf-8-sig', newline='') as target:
                writer = csv.writer(target)
                writer.writerow(['二级编排工单号', '环节名称', '结束时间', '处理人', '处理意见'])
                writer.writerows([
                    ['A', '资源反馈', '2026/8/6 10:09:08', '人工', ''],
                    ['A', '资源反馈', '2026/8/3 13:02:00', '自动处理1', ''],
                    ['A', '组网方案', '2026/8/6 10:09:08', '人工', ''],
                    ['A', '组网方案', '2026/8/6 10:09:09', '系统自动', ''],
                    ['A', '归档审核', '2026/8/6 10:09:08', '系统自动', ''],
                    ['A', '归档审核', '2026/8/6 10:09:08', '最终人工', ''],
                ])
            with sqlite3.connect(':memory:') as cache:
                cache.execute('CREATE TABLE assets(order_no TEXT,stage TEXT,ended TEXT,payload TEXT,PRIMARY KEY(order_no,stage))')
                load_assets(cache, path)
                selected = {s: json.loads(p)['处理人'] for s, p in cache.execute('SELECT stage,payload FROM assets')}
                self.assertEqual(selected, {'资源反馈': '人工', '组网方案': '系统自动', '归档审核': '最终人工'})

    def test_candidate_stages_and_missing_handlers_have_independent_denominators(self):
        rows = []
        for kind in ['开通', '变更', '拆除']:
            row = dict.fromkeys(COLUMNS, '')
            row.update(订单状态='已完成', 业务类型='互联网专线', 订单类型=kind, 调整类型='移机', 地市='杭州市')
            for _, field in REMOVAL if kind == '拆除' else OPENING:
                row[field] = '账号自动处理1'
            rows.append(row)
        rows[0]['资源反馈'] = ''
        results = aggregate(rows, '2026-08')
        overall = {r['metric_code']: (r['numerator'], r['denominator']) for r in results if r['dimension_type'] == 'month_all_stages'}
        self.assertEqual(overall['internet_opening_automation_rate'], (8, 8))
        self.assertEqual(overall['internet_move_automation_rate'], (9, 9))
        self.assertEqual(overall['internet_removal_automation_rate'], (6, 6))
        self.assertFalse(automatic('系统管理员'))
        self.assertTrue(automatic(' 系统自动 '))

    def test_invalid_time_rejected(self):
        with self.assertRaises(ValueError):
            timestamp('')

    def test_raw_move_filter_requires_exact_adjustment_type(self):
        for adjustment in ('停机', '复机', '扩容', '', None):
            self.assertFalse(is_move_order({'订单类型': '变更', '调整类型': adjustment}))
        for adjustment in (' 移机 ', '部分移机', '内部移机'):
            self.assertTrue(is_move_order({'订单类型': '变更', '调整类型': adjustment}))
        self.assertFalse(is_move_order({'订单类型': '开通', '调整类型': '移机'}))
        self.assertTrue(is_move_order({'订单类型': '变更', 'source_payload': '{"调整类型":"移机"}'}))
        self.assertFalse(is_move_order({'订单类型': '变更'}))

    def test_business_groups_isolate_counts_and_video_excludes_video_monitoring(self):
        rows = []
        for business in ['互联网专线', 'MPLS-VPN专线', '传输专线', '行业视频MV专线', '视频监控']:
            for kind in ['开通', '变更', '拆除']:
                row = dict.fromkeys(COLUMNS, '系统自动')
                row.update(订单状态='已完成', 业务类型=business, 订单类型=kind, 调整类型='移机', 地市='杭州市')
                rows.append(row)
        next(row for row in rows if row['业务类型'] == '行业视频MV专线'
             and row['订单类型'] == '拆除')['组织资源释放'] = ''
        ignored = dict(rows[0], 订单状态='处理中')
        rows.append(ignored)
        for prefix, orders in [('internet', 1), ('mpls', 1), ('transmission', 1), ('video', 1)]:
            result_rows = aggregate(rows, '2026-09', prefix)
            overall = {r['metric_code']: r for r in result_rows if r['dimension_type'] == 'month_all_stages'}
            for action, stages in [('opening', 9), ('move', 9), ('removal', 6)]:
                item = overall[f'{prefix}_{action}_automation_rate']
                expected = orders * stages - (1 if prefix == 'video' and action == 'removal' else 0)
                self.assertEqual(item['denominator'], expected)
                self.assertEqual(item['numerator'], expected)
            for stage in ['受理', '组网方案']:
                province = next(r for r in result_rows if r['metric_code'] == f'{prefix}_opening_automation_rate'
                                and r['dimension_type'] == 'month_stage' and r['dimension']['stage'] == stage)
                cities = [r for r in result_rows if r['metric_code'] == province['metric_code']
                          and r['dimension_type'] == 'month_city_stage' and r['dimension']['stage'] == stage]
                self.assertEqual(sum(r['numerator'] for r in cities), province['numerator'])
                self.assertEqual(sum(r['denominator'] for r in cities), province['denominator'])

    def test_auxiliary_video_mapping_excludes_video_monitoring_and_its_reasons(self):
        path = Path(__file__).resolve().parents[1] / 'skills/calculate-orchestration-opening-metrics/scripts/calculate_manual_csv.py'
        spec = importlib.util.spec_from_file_location('auxiliary_automation_test', path)
        auxiliary = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auxiliary)
        rows = []
        for index, business in enumerate(['行业视频MV专线', '行业视频MPLS-VPN专线', '视频监控', '视频监控专线']):
            rows.append({'二级编排工单号': str(index), '业务类型': business, '工单类型': '开通',
                         '环节名称': '组网方案', '地市': '杭州市', '处理人': '人工甲', '处理意见': '工程施工'})
        result = auxiliary.calculate_metrics(None, '视频监控MV专线', rows)
        province = result['metrics']['视频监控MV专线-开通-组网方案自动率']['全省']
        self.assertEqual(province['目标环节工单数'], 2)
        self.assertEqual(result['opening_network_nonautomatic_reasons']['全省']['工程施工工单数'], 2)

    def test_auxiliary_csv_uses_preselected_move_orders(self):
        path = Path(__file__).resolve().parents[1] / 'skills/calculate-orchestration-opening-metrics/scripts/calculate_manual_csv.py'
        spec = importlib.util.spec_from_file_location('auxiliary_move_test', path)
        auxiliary = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auxiliary)
        base = {'业务类型': '互联网专线', '工单类型': '变更', '环节名称': '组网方案',
                '地市': '杭州市', '处理人': '自动处理1', '处理意见': ''}
        rows = [dict(base, 二级编排工单号='move-A'), dict(base, 二级编排工单号='stop-B')]
        with self.assertRaisesRegex(ValueError, '缺少调整类型'):
            auxiliary.calculate_metrics(None, source_rows=rows)
        result = auxiliary.calculate_metrics(None, source_rows=rows, move_order_ids={'move-A'})
        self.assertEqual(result['metrics']['互联网专线-移机-组网方案自动率']['全省']['目标环节工单数'], 1)

    def test_slash_cleaning_depends_on_order_type(self):
        opening = {'订单类型': '开通', '报结人': ' / ', '资源查询受理人': '/'}
        move = {'订单类型': '变更', '资源分配受理人': '/', '资源查询受理人': '/'}
        removal = {'订单类型': '拆除', '方案设计处理人': '/', '资源分配受理人': '/',
                   '资源查询受理人': ' / ', '报结人': '自动/处理'}
        self.assertEqual(excluded_fields(opening), ['报结人'])
        self.assertEqual(excluded_fields(move), ['资源分配受理人'])
        self.assertEqual(excluded_fields(removal), ['资源查询受理人'])
        self.assertEqual(excluded_fields({'订单类型': '开通', '受理人': None,
                                          '方案设计处理人': '', '报结人': '自动/处理'}), [])
        self.assertEqual(excluded_fields({'订单类型': '激活', '受理人': '/'}), [])

    def test_slashes_exclude_individual_stages_not_orders(self):
        for prefix, business in [('internet', '互联网专线'), ('mpls', 'MPLS-VPN专线'),
                                 ('transmission', '传输专线'), ('video', '行业视频MV专线')]:
            for kind, action, defs in [('开通', 'opening', OPENING), ('变更', 'move', OPENING),
                                       ('拆除', 'removal', REMOVAL)]:
                with self.subTest(business=business, kind=kind):
                    row = dict.fromkeys(COLUMNS, '/')
                    row.update(订单状态='已完成', 业务类型=business, 订单类型=kind, 调整类型='移机', 地市='杭州市',
                               受理人='系统自动', 配置激活处理人='人工甲')
                    other_city = dict(row, 地市='嘉兴市', 受理人='人工乙', 配置激活处理人='系统自动')
                    other_city['报结人'] = '自动/处理'
                    results = aggregate([row, other_city], '2026-09', prefix)
                    code = f'{prefix}_{action}_automation_rate'
                    def one(dimension, stage=None, city=None):
                        return next(r for r in results if r['metric_code'] == code and r['dimension_type'] == dimension
                                    and (stage is None or r['dimension'].get('stage') == stage)
                                    and (city is None or r['dimension'].get('city') == city))
                    self.assertEqual((one('month_all_stages')['numerator'], one('month_all_stages')['denominator']), (3, 5))
                    self.assertEqual(one('month_stage', '报结')['denominator'], 1)
                    skipped = one('month_stage', '开通结果审核')
                    self.assertEqual((skipped['numerator'], skipped['denominator'], skipped['metric_value']), (0, 0, None))
                    if kind != '开通':
                        activation = next(r for r in results if r['metric_code'] == f'{prefix}_{action}_activation_rate'
                                          and r['dimension'].get('city') == '全省合计')
                        self.assertEqual((activation['numerator'], activation['denominator']), (1, 2))

    def test_asset_missing_values_remain_empty_and_match_details_are_preserved(self):
        matches = {'资源反馈': {'处理人': '  ', '处理意见': '原始空值'},
                   '组网方案': {'处理人': ' 自动处理1 '}}
        self.assertEqual(asset_handler(matches, '资源反馈'), '')
        self.assertEqual(asset_handler(matches, '归档审核'), '')
        self.assertEqual(asset_handler(matches, '组网方案'), '自动处理1')
        self.assertEqual(matches['资源反馈']['处理人'], '  ')
        for missing in ('/', ' / ', '', '  ', None):
            self.assertFalse(stage_participates(missing))
        self.assertTrue(stage_participates('自动/处理'))
        self.assertTrue(stage_participates('系统管理员'))

    def test_path_rules_fill_only_explicit_empty_stages(self):
        for business in ('互联网专线', 'MPLS-VPN专线', '传输专线'):
            for kind in ('开通', '变更', '拆除'):
                row = dict.fromkeys(ASSET_STAGES, '')
                row.update(业务类型=business, 订单类型=kind, 资源查询受理人='')
                apply_asset_path_rules(row)
                self.assertEqual(row['归档审核'], '/')
                self.assertEqual(row['组织资源释放'], '/' if kind in ('开通', '变更') else '')
                self.assertEqual(row['资源查询受理人'], '')
                expected = {'开通': ['组网方案', '资源反馈'],
                            '变更': ['组网方案', '资源反馈'],
                            '拆除': ['组织资源释放']}[kind]
                self.assertEqual(pending_asset_stages(row), expected)
        voice = dict.fromkeys(ASSET_STAGES, None)
        voice.update(业务类型='语音专线', 订单类型='拆除', 资源查询受理人=None)
        self.assertEqual(apply_asset_path_rules(voice), ['组网方案', '资源反馈'])
        self.assertIsNone(voice['资源查询受理人'])
        self.assertEqual(pending_asset_stages(voice), ['组织资源释放', '归档审核'])
        existing = dict.fromkeys(ASSET_STAGES, '人工甲')
        existing.update(业务类型='互联网专线', 订单类型='开通')
        self.assertEqual(apply_asset_path_rules(existing), [])
        self.assertEqual(existing['归档审核'], '人工甲')
        existing.update(订单类型='拆除')
        self.assertEqual(apply_asset_path_rules(existing), [])
        self.assertEqual(existing['组网方案'], '人工甲')
        self.assertEqual(existing['资源反馈'], '人工甲')

    def test_stop_resume_asset_blanks_are_not_log_candidates(self):
        for adjustment in ('停机', '复机'):
            for business in ('互联网专线', '语音专线', '行业视频MV专线'):
                row = dict.fromkeys(ASSET_STAGES, '')
                row.update(订单类型='变更', 调整类型=adjustment, 业务类型=business, 受理人='系统自动')
                self.assertEqual(set(apply_asset_path_rules(row)), set(ASSET_STAGES))
                self.assertEqual(pending_asset_stages(row), [])
                self.assertEqual(row['受理人'], '系统自动')
                row['资源反馈'] = '人工甲'
                apply_asset_path_rules(row)
                self.assertEqual(row['资源反馈'], '人工甲')
        row = dict.fromkeys(ASSET_STAGES, '')
        row.update(订单类型='变更', 调整类型='内部移机', 业务类型='语音专线')
        apply_asset_path_rules(row)
        self.assertEqual(pending_asset_stages(row), ['组网方案', '资源反馈', '归档审核'])

    def test_presentation_preserves_unavailable_stages_without_zero_rate_or_missing_error(self):
        from reporting.database_results import Results, build_data
        source = []
        for kind in ('开通', '变更'):
            row = dict.fromkeys(COLUMNS, '/')
            row.update(订单状态='已完成', 业务类型='互联网专线', 订单类型=kind, 调整类型='移机', 地市='杭州市', 受理人='人工甲')
            source.append(row)
        stored = []
        for index, item in enumerate(aggregate(source, '2026-09')):
            stored.append(dict(item, result_id=index, metric_run_id='test-run'))
        stop = dict.fromkeys(COLUMNS, '/')
        stop.update(订单状态='已完成', 业务类型='互联网专线', 订单类型='变更', 调整类型='停机',
                    地市='湖州市', 配置激活处理人='系统自动')
        for index, item in enumerate(aggregate_stop_resume([stop], '2026-09', 'internet'), start=len(stored)):
            stored.append(dict(item, result_id=index, metric_run_id='test-run'))

        def fake_init(db, database, month):
            db.database = 'simulation'
            db.month, db.start, db.end = month, '2026-09-01', '2026-09-30'
            db.rows = {'orchestration_opening_metrics': stored}
            db.runs = {'orchestration_opening_metrics': {'metric_run_id': 'test-run'}}
            db.used, db.missing = {}, {}

        with patch.object(Results, '__init__', fake_init):
            data = build_data(None, '2026-09')
        opening = data['internetAuto']
        self.assertEqual(opening['rates'][opening['labels'].index('受理')], 0)
        self.assertIsNone(opening['rates'][opening['labels'].index('方案设计')])
        self.assertEqual(opening['overallRate'], 0)
        self.assertEqual(data['internetMoveAuto']['activationRates'], [None] * 11)
        stop_data = data['stopResumeBusinesses'][0]
        self.assertEqual(stop_data['overallRate'], 1)
        self.assertEqual(stop_data['cities'][1], '湖州')
        self.assertEqual(stop_data['activationRates'][1], 1)
        self.assertIsNone(stop_data['activationRates'][0])
        self.assertIsNone(stop_data['rates'][0])
        self.assertIsNone(stop_data['mom'])
        self.assertIsNone(stop_data['previousOverallRate'])
        zero_stage_errors = [row for row in data['dataAudit']['missing']
                             if row.get('metric_code') == 'internet_opening_automation_rate'
                             and row.get('dimension', {}).get('stage') == '方案设计']
        self.assertEqual(zero_stage_errors, [])

    def test_build_keeps_slash_orders_and_does_not_fetch_logs_without_cookie(self):
        raw = dict.fromkeys(COLUMNS, '/')
        raw.update(订单号='video-A', 订单结束时间='2026-09-05 10:00:00',
                   订单类型='开通', 订单状态='已完成', 业务类型='行业视频MV专线', 地市='杭州市', 受理人='系统自动')
        raw_rows = [raw, dict(raw, 订单号=''), dict(raw, 订单号='move-A', 订单类型='变更', 调整类型='移机')]
        raw_rows.extend(dict(raw, 订单号=f'other-business-{index}', 业务类型=business)
                        for index, business in enumerate(['视频监控', '语音专线', 'E企组网']))
        raw_rows.extend(dict(raw, 订单号=f'non-move-{index}', 订单类型='变更', 调整类型=adjustment)
                        for index, adjustment in enumerate(['停机', '内部移机', '部分移机', '', '复机']))
        stored = []

        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def execute(self, sql, params):
                if 'FROM orch_opening' in sql:
                    self.records = list(raw_rows)
                else:
                    self.records = [row for row in stored if row['业务类型'] in params[2:]]
            def fetchmany(self, size):
                batch, self.records = self.records[:size], self.records[size:]
                return batch
            def __iter__(self): return iter(self.records)

        class Connection:
            _connection = SimpleNamespace(cursor=lambda *args: Cursor())
            def execute(self, sql, params=None):
                return SimpleNamespace(fetchall=lambda: [{'Field': c} for c in COLUMNS])
            def executemany(self, sql, values):
                columns = ('report_month', 'build_id', *COLUMNS, 'source_payload', 'asset_matches')
                stored.extend(dict(zip(columns, value)) for value in values)

        @contextmanager
        def fake_connect(_database):
            yield Connection()

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'asset.csv'
            with path.open('w', encoding='utf-8-sig', newline='') as target:
                writer = csv.writer(target)
                writer.writerow(['二级编排工单号', '环节名称', '结束时间', '处理人', '处理意见'])
                writer.writerow(['video-A', '组网方案', '2026-09-01 10:00:00', '', '原始空值'])
            with patch('metrics.opening.automation_intermediate.connect', fake_connect), \
                 patch('metrics.opening.process_log_backfill.backfill') as fetch:
                results, audit = build(None, '2026-09', path, Path(temp))
                fetch.assert_not_called()
            self.assertEqual({row['订单号'] for row in stored}, {'video-A', 'move-A', 'non-move-0', 'non-move-1', 'non-move-2', 'non-move-4'})
            opening = next(row for row in stored if row['订单号'] == 'video-A')
            self.assertEqual([opening[stage] for stage in ASSET_STAGES], ['', '', '/', ''])
            self.assertEqual(opening['方案设计处理人'], '/')
            self.assertEqual(json.loads(opening['asset_matches'])['组网方案']['处理意见'], '原始空值')
            self.assertEqual(audit['counts']['excluded_rows'], 5)
            self.assertEqual(audit['counts']['excluded_other_businesses'], 3)
            self.assertEqual(audit['counts']['excluded_other_changes'], 1)
            move = next(r for r in results if r['metric_code'] == 'video_move_automation_rate'
                        and r['dimension_type'] == 'month_all_stages')
            self.assertEqual((move['numerator'], move['denominator']), (3, 3))
            overall = next(r for r in results if r['metric_code'] == 'video_opening_automation_rate'
                           and r['dimension_type'] == 'month_all_stages')
            self.assertEqual((overall['numerator'], overall['denominator']), (1, 1))

    def test_process_log_queries_any_blank_and_preserves_slashes_and_handlers(self):
        rows = {
            'all-slashes': {'业务类型': '互联网专线', **dict.fromkeys(ASSET_STAGES, ' / ')},
            'partial': {'业务类型': '互联网专线', **dict.fromkeys(ASSET_STAGES, '/'),
                        '资源反馈': '人工甲', '组网方案': ''},
            'old-blanks': {'业务类型': '互联网专线', **dict.fromkeys(ASSET_STAGES, '')},
            'mpls': {'业务类型': 'MPLS-VPN专线', **dict.fromkeys(ASSET_STAGES, '/'), '资源反馈': None},
            'no-data': dict.fromkeys(ASSET_STAGES, ''),
            'login-fail': {**dict.fromkeys(ASSET_STAGES, '/'), '组网方案': ''},
            'network-fail': {**dict.fromkeys(ASSET_STAGES, '/'), '组网方案': ''},
        }
        fetched = []

        class Connection:
            def execute(self, sql, params):
                if sql.startswith('SELECT'):
                    for stage in ASSET_STAGES:
                        assert f"TRIM(COALESCE(`{stage}`,''))=''" in sql
                    assert ' OR ' in sql
                    selected = [dict(row, 订单号=key) for key, row in rows.items()
                                if pending_asset_stages(row)]
                    return SimpleNamespace(fetchall=lambda: selected)
                stage = next(stage for stage in ASSET_STAGES if f'SET `{stage}`=' in sql)
                assert f"TRIM(COALESCE(`{stage}`,''))=''" in sql
                updater, _month, _build, order = params
                rows[order][stage] = updater
                return SimpleNamespace(_cursor=SimpleNamespace(rowcount=1))

        @contextmanager
        def fake_connect(_database):
            yield Connection()

        def fake_fetch(_session, order):
            fetched.append(order)
            if order == 'no-data':
                raise NoDataFound('查无订单')
            if order == 'login-fail':
                raise RuntimeError('HTTP 401')
            if order == 'network-fail':
                import requests
                raise requests.Timeout('网络超时')
            return {'data': [
                {'taskDisplayName': stage, 'updateDate': '2026-09-02 10:00:00', 'updater': value}
                for stage, value in [('组网方案', ' 自动处理1 '), ('资源反馈', ''), ('归档审核', '/')]]}

        with patch('metrics.opening.process_log_backfill.connect', fake_connect), \
             patch('metrics.opening.process_log_backfill._fetch_logs', fake_fetch), \
             patch('metrics.opening.process_log_backfill.read_cookie_file', return_value='abc123'), \
             patch('requests.Session'), patch.dict('sys.modules', {'truststore': None}):
            audit = backfill(None, '2026-09', 'test-build')
        self.assertEqual(fetched, ['partial', 'old-blanks', 'mpls', 'no-data', 'login-fail', 'network-fail'])
        self.assertEqual(rows['all-slashes']['组网方案'], ' / ')
        self.assertEqual(rows['partial']['组网方案'], '自动处理1')
        self.assertEqual(rows['partial']['资源反馈'], '人工甲')
        self.assertEqual(rows['partial']['归档审核'], '/')
        self.assertEqual(rows['old-blanks']['资源反馈'], '')
        self.assertEqual(rows['old-blanks']['归档审核'], '/')
        self.assertEqual(rows['old-blanks']['组织资源释放'], '/')
        self.assertIsNone(rows['mpls']['资源反馈'])
        self.assertEqual([rows['no-data'][s] for s in ASSET_STAGES], ['/'] * 4)
        self.assertEqual(rows['login-fail']['组网方案'], '')
        self.assertEqual(rows['network-fail']['组网方案'], '')
        self.assertEqual(audit['selected_orders'], 6)
        self.assertEqual(audit['filled_orders'], 3)
        self.assertEqual(audit['failed_orders'], 2)
        self.assertEqual(sum(audit['filled_stages'].values()), 8)

    def test_legacy_manual_json_cannot_override_database_automation(self):
        from reporting.manual_results import apply_results, AUTOMATION
        data = {key: {'automationSource': 'intermediate_orchestration_orders', 'network': {'rates': [0.5]}}
                for key in ('internetAuto', 'internetMoveAuto', 'internetRemovalAuto')}
        # No legacy automation metrics: only the retained reasons are needed.
        document = {'opening_network_nonautomatic_reasons': {
            '地市': {}, '全省': {'工程施工工单数': 0}}}
        apply_results(data, {AUTOMATION: document}, {'missing': []}, None)
        self.assertEqual(data['internetAuto']['network']['rates'], [0.5])
        self.assertIn('manualReasons', data['internetAuto'])


if __name__ == '__main__':
    unittest.main()
