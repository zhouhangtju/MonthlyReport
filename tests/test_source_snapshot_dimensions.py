from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, 'D:/MonthlyReport')
candidate = ROOT / 'storage/terminal_recovery.py'
spec = importlib.util.spec_from_file_location('snapshot_under_test', candidate)
snapshots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshots)


class SnapshotDimensionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.connection = sqlite3.connect(':memory:')
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript('''
            CREATE TABLE tr_source_snapshot(snapshot_id TEXT PRIMARY KEY, dataset_code TEXT,
                period_start TEXT, period_end TEXT, etl_run_id TEXT, created_at TEXT,
                filename TEXT, sha256 TEXT, row_count INTEGER NOT NULL, workbook BLOB);
            CREATE TABLE tr_source_row(snapshot_id TEXT, source_row_number INTEGER, cells_json TEXT,
                PRIMARY KEY(snapshot_id,source_row_number));
        ''')
        self.connection.commit()
        self.fail = False
        connection = self.connection
        owner = self
        class Proxy:
            def execute(self, *args):
                return connection.execute(*args)
            def executemany(self, sql, rows):
                for i, row in enumerate(rows):
                    connection.execute(sql, row)
                    if owner.fail and i == 1:
                        raise RuntimeError('injected snapshot failure')
        @contextmanager
        def connect(_database):
            with connection:
                yield Proxy()
        self.patches = [patch.object(snapshots, 'connect', connect),
                        patch.object(snapshots, 'initialize_database')]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def tearDown(self):
        self.connection.close()
        self.directory.cleanup()

    def source(self, streaming=False, rows=None):
        path = self.root / ('stream.xlsx' if streaming else 'normal.xlsx')
        book = Workbook(write_only=streaming)
        sheet = book.create_sheet('Sheet') if streaming else book.active
        for row in rows if rows is not None else [['identifier', 'quantity'], ['00123', 7], ['00123', 7]]:
            sheet.append(row)
        if not streaming:
            sheet['A1'].font = Font(bold=True)
        book.save(path)
        book.close()
        return path

    def save(self, path):
        return snapshots.save_source(None, 'integration_removal_order', path,
                                     '2026-11-01', '2026-11-30', 'test_etl')

    def assert_snapshot(self, snapshot, expected_count, path):
        meta = self.connection.execute('SELECT * FROM tr_source_snapshot WHERE snapshot_id=?', (snapshot,)).fetchone()
        rows = self.connection.execute('SELECT * FROM tr_source_row WHERE snapshot_id=? ORDER BY source_row_number', (snapshot,)).fetchall()
        self.assertEqual(meta['row_count'], expected_count)
        self.assertEqual([row['source_row_number'] for row in rows], list(range(1, expected_count + 1)))
        self.assertEqual(meta['workbook'], path.read_bytes())
        self.assertEqual(meta['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_stream_without_dimensions_counts_and_restores(self):
        path = self.source(True, [['id', 'qty'], ['00123', 7], [], ['00123', 7]])
        book = load_workbook(path, read_only=True)
        self.assertIsNone(book.active.max_row)
        book.close()
        snapshot = self.save(path)
        self.assert_snapshot(snapshot, 4, path)
        output = self.root / 'restored'
        with patch.object(snapshots, 'SOURCE_FILES', {'integration_removal_order': 'source_{month}.xlsx'}):
            snapshots.restore_sources(None, '2026-11-01', '2026-11-30', output)
        restored = load_workbook(output / 'source_2026-11.xlsx')
        self.assertEqual(restored.active['A2'].value, '00123')
        self.assertEqual(restored.active['B4'].value, 7)
        restored.close()

    def test_normal_workbook_retains_count_bytes_and_style(self):
        path = self.source()
        self.assert_snapshot(self.save(path), 3, path)
        book = load_workbook(path)
        self.assertTrue(book.active['A1'].font.bold)
        book.close()

    def test_stream_header_only_and_empty_workbooks(self):
        for rows, count in [([['id', 'quantity']], 1), ([], 0)]:
            with self.subTest(count=count):
                path = self.source(True, rows)
                self.assert_snapshot(self.save(path), count, path)

    def test_failed_snapshot_rolls_back_metadata_and_partial_rows(self):
        path = self.source(True)
        self.fail = True
        with self.assertRaisesRegex(RuntimeError, 'injected'):
            self.save(path)
        self.assertEqual(self.connection.execute('SELECT COUNT(*) FROM tr_source_snapshot').fetchone()[0], 0)
        self.assertEqual(self.connection.execute('SELECT COUNT(*) FROM tr_source_row').fetchone()[0], 0)

    def test_large_stock_workbook(self):
        from collector.integration.material_api import write_records
        path = self.root / 'large.xlsx'
        write_records(path, [{'materialsName': '设备', 'repairSnNofaultNum': 2}] * 30000, 'inventory')
        self.assert_snapshot(self.save(path), 30001, path)


if __name__ == '__main__':
    unittest.main()
