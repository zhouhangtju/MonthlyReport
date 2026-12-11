import importlib.util
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from openpyxl import Workbook, load_workbook

ROOT = Path('D:/MonthlyReport')
sys.path.insert(0, str(ROOT))
staged = Path(__file__).resolve().parents[1] / 'collector/integration/fetch_terminal_inventory.py'
spec = importlib.util.spec_from_file_location('inventory_export_under_test', staged if staged.exists() else ROOT / 'collector/integration/fetch_terminal_inventory.py')
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)


def workbook_bytes(headers=None, rows=None):
    headers = headers or ['序号', '地市', '区县', '物料名称', '型号', '物料ID', '返修物资-正常SN', '回收物资-正常SN']
    rows = [[1, '杭州', '上城', '设备', 'X1', '00123', 2, 3]] if rows is None else rows
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


class InventoryExportTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'export.xlsx'

    def tearDown(self):
        self.directory.cleanup()

    def test_maps_exact_normal_sn_fields_and_preserves_identifiers(self):
        self.path.write_bytes(workbook_bytes())
        rows, audit = inventory.read_export(self.path)
        self.assertEqual(rows[0]['repairSnNofaultNum'], 2)
        self.assertEqual(rows[0]['recoverySnNofaultNum'], 3)
        self.assertEqual(rows[0]['materialsId'], '00123')
        self.assertNotIn('repairSnNum', rows[0])
        self.assertNotIn('number', rows[0])
        self.assertIn('repairSnNum', audit['unavailable_api_fields'])

    def test_missing_quantity_column_rejected(self):
        self.path.write_bytes(workbook_bytes(['地市', '物料名称', '型号', '返修物资-正常SN'], [['杭州', '设备', 'X', 2]]))
        with self.assertRaisesRegex(ValueError, '回收物资-正常SN'):
            inventory.read_export(self.path)

    def test_empty_export_rejected(self):
        self.path.write_bytes(workbook_bytes(rows=[]))
        with self.assertRaisesRegex(ValueError, '没有有效数据'):
            inventory.read_export(self.path)

    def test_duplicate_mapping_rejected(self):
        headers = ['地市', 'regionName', '物料名称', '型号', '返修物资-正常SN', '回收物资-正常SN']
        self.path.write_bytes(workbook_bytes(headers, [['杭州', '宁波', '设备', 'X', 1, 2]]))
        with self.assertRaisesRegex(ValueError, '映射冲突'):
            inventory.read_export(self.path)

    def test_unknown_columns_and_blank_quantity_preserved(self):
        headers = ['地市', '物料名称', '型号', '返修物资-正常SN', '回收物资-正常SN', '扩展备注']
        self.path.write_bytes(workbook_bytes(headers, [['杭州', '设备', 'X', None, 0, '备注']]))
        rows, _ = inventory.read_export(self.path)
        self.assertIsNone(rows[0]['repairSnNofaultNum'])
        self.assertEqual(rows[0]['recoverySnNofaultNum'], 0)
        self.assertEqual(rows[0]['扩展备注'], '备注')

    def run_collect(self, content, mode):
        session = MagicMock()
        session.__enter__.return_value = session
        session.post.return_value.content = content
        finished = {'files': {}, 'etl': {'integration_terminal_inventory': {'run_id': 'etl_test', 'failed': 0}}}
        @contextmanager
        def directory(*args):
            yield Path(self.directory.name)
        with patch.object(inventory.requests, 'Session', return_value=session), \
             patch.object(inventory.common, 'login', return_value=session), \
             patch.object(inventory.common, 'extract_token', return_value='test'), \
             patch.object(inventory.common, 'download_directory', directory), \
             patch.object(inventory.common, 'finish_exports', return_value=finished) as finish, \
             patch('storage.terminal_recovery.save_source', return_value={'snapshot_id': 'test_snapshot'}) as save:
            result = inventory.collect('2026-11', mode=mode, output_dir=Path(self.directory.name))
            self.assertEqual(session.post.call_count, 1)
            self.assertTrue(session.post.call_args.args[0].endswith('/count-all/export'))
            self.assertNotIn('pageNum', session.post.call_args.kwargs['json'])
            files = finish.call_args.args[0]
            normalized = files['integration_terminal_inventory']
            workbook = load_workbook(normalized, read_only=True, data_only=True)
            rows = list(workbook.active.values)
            workbook.close()
            self.assertEqual(rows[1][rows[0].index('repairSnNofaultNum')], 2)
            self.assertEqual(rows[1][rows[0].index('recoverySnNofaultNum')], 3)
            self.assertIsNone(rows[1][rows[0].index('repairSnNum')])
            self.assertEqual(save.call_count, 0 if mode == 'file' else 1)
            if mode != 'file':
                original = save.call_args.args[2]
                self.assertEqual(original.read_bytes(), content)
                self.assertEqual(save.call_args.args[-1], 'etl_test')
            return result

    def test_both_downloads_once_and_saves_original_snapshot(self):
        result = self.run_collect(workbook_bytes(), 'both')
        self.assertEqual(result['record_count'], 1)
        self.assertIn('platform_export_snapshot', result)

    def test_file_mode_does_not_save_database_snapshot(self):
        result = self.run_collect(workbook_bytes(), 'file')
        self.assertNotIn('platform_export_snapshot', result)

    def test_database_mode_omits_persistent_export_path(self):
        result = self.run_collect(workbook_bytes(), 'database')
        self.assertNotIn('platform_export', result)

    def test_non_excel_response_stops_before_import(self):
        session = MagicMock()
        session.__enter__.return_value = session
        session.post.return_value.content = b'{"code":500}'
        with patch.object(inventory.requests, 'Session', return_value=session), \
             patch.object(inventory.common, 'login', return_value=session), \
             patch.object(inventory.common, 'extract_token', return_value='test'), \
             patch.object(inventory.common, 'finish_exports') as finish:
            with self.assertRaises(Exception):
                inventory.collect('2026-11', 'both', Path(self.directory.name))
            finish.assert_not_called()


if __name__ == '__main__':
    unittest.main()
