import unittest
from unittest.mock import MagicMock, patch

from database import db_cursor


class TransactionTests(unittest.TestCase):
    def test_success_commits_before_returning_connection(self):
        conn = MagicMock()
        with patch('database.get_conn', return_value=conn), patch('database.put_conn') as release:
            with db_cursor():
                pass
            conn.commit.assert_called_once()
            conn.rollback.assert_not_called()
            conn.cursor.return_value.close.assert_called_once()
            release.assert_called_once_with(conn)

    def test_failure_rolls_back_and_releases_connection(self):
        conn = MagicMock()
        with patch('database.get_conn', return_value=conn), patch('database.put_conn') as release:
            with self.assertRaises(ValueError):
                with db_cursor():
                    raise ValueError('failed write')
            conn.rollback.assert_called_once()
            conn.commit.assert_not_called()
            release.assert_called_once_with(conn)

    def test_commit_failure_rolls_back_and_releases_connection(self):
        conn = MagicMock()
        conn.commit.side_effect = RuntimeError('commit failed')
        with patch('database.get_conn', return_value=conn), patch('database.put_conn') as release:
            with self.assertRaises(RuntimeError):
                with db_cursor():
                    pass
            conn.rollback.assert_called_once()
            conn.cursor.return_value.close.assert_called_once()
            release.assert_called_once_with(conn)


if __name__ == '__main__':
    unittest.main()
