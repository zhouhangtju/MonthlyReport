from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from collector.integration.material_api import write_records


class MaterialWriterTests(unittest.TestCase):
    def test_streams_and_preserves_text_and_quantity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'stock.xlsx'
            progress = []
            rows = [{'materialsName': '=1+1', 'model': '00123',
                     'repairSnNofaultNum': 2, 'recoverySnNofaultNum': 0,
                     'custom': {'备注': '原值'}}] * 2001
            with patch('collector.integration.material_api.Workbook', wraps=Workbook) as constructor:
                write_records(path, rows, 'inventory', progress=lambda done, total: progress.append((done, total)))
            constructor.assert_called_once_with(write_only=True)
            self.assertEqual(progress, [(2000, 2001), (2001, 2001)])
            book = load_workbook(path, read_only=True, data_only=False)
            iterator = iter(book.active)
            headers = [c.value for c in next(iterator)]
            count, quantity = 0, 0
            for row in iterator:
                count += 1
                name = row[headers.index('materialsName')]
                self.assertEqual((name.value, name.data_type), ('=1+1', 's'))
                self.assertEqual(row[headers.index('model')].value, '00123')
                quantity += row[headers.index('repairSnNofaultNum')].value
            book.close()
            self.assertEqual((count, quantity), (2001, 4002))

    def test_outbound_keeps_legacy_mapping_and_actual_sn_columns(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'outbound.xlsx'
            write_records(path, [{'regionName': '杭州', 'materialName': '设备',
                                 'newSnNum': 4, 'repairSnNum': 5,
                                 'recoverySnNum': 6, 'recoveryNosnNum': 7}], 'outbound')
            book = load_workbook(path, read_only=True, data_only=True)
            iterator = book.active.values
            headers = next(iterator)
            values = next(iterator)
            for key, expected in [('地市', '杭州'), ('新物资数量', 4), ('返修物资数量', 5),
                                  ('回收物资数量', 7), ('recoverySnNum', 6)]:
                self.assertEqual(values[headers.index(key)], expected)
            iterator.close()
            book.close()

    def test_empty_input_keeps_configured_header(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'empty.xlsx'
            write_records(path, [], 'inventory')
            book = load_workbook(path, read_only=True)
            rows = list(book.active.values)
            book.close()
            self.assertEqual(len(rows), 1)
            self.assertIn('repairSnNofaultNum', rows[0])
