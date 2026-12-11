import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from metrics.opening import process_log_backfill as logs


class ProcessLogLoginTests(unittest.TestCase):
    def test_read_file_with_saved_newline(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'cookie.txt'
            path.write_text(logs.TOKEN_NAME + '=test-token\n', encoding='utf-8')
            self.assertEqual(logs.read_cookie_file(path), 'test-token')
            path.write_text('invalid;secret', encoding='utf-8')
            with self.assertRaises(ValueError) as error:
                logs.read_cookie_file(path)
            self.assertNotIn('secret', str(error.exception))

    def test_login_failure_does_not_read_stale_file(self):
        with patch.object(logs.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'login')), \
             patch.object(logs, 'read_cookie_file') as read:
            with self.assertRaises(RuntimeError):
                logs.refresh_cookie()
            read.assert_not_called()

    def test_login_success_then_validate_saved_file(self):
        with patch.object(logs.subprocess, 'run') as login, \
             patch.object(logs, 'read_cookie_file', return_value='test-token') as read:
            logs.refresh_cookie()
            self.assertTrue(login.call_args.kwargs['check'])
            self.assertEqual(Path(login.call_args.args[0][1]).name, 'login_save_cookie.py')
            read.assert_called_once_with()

    def test_missing_file_fails_before_network(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(logs, 'COOKIE_FILE', Path(folder) / 'missing.txt'), \
                 patch.object(logs, 'connect') as connection:
                with self.assertRaises(ValueError):
                    logs.backfill(None, '2026-09', 'test')
                connection.assert_not_called()


if __name__ == '__main__':
    unittest.main()
