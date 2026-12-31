"""Real SQLite schema failure must not leak a connection."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase,mock
from core import engine

class DatabaseOpenFailure(TestCase):
    def test_invalid_database_closes_connection_before_propagating_error(self):
        with TemporaryDirectory() as d, mock.patch.object(engine,'DB',Path(d)/'bad.sqlite'):
            engine.DB.write_bytes(b'not a SQLite database')
            opened=[]; connect=sqlite3.connect
            def track(*args,**kw):
                conn=connect(*args,**kw); opened.append(conn); return conn
            try:
                with mock.patch.object(engine.sqlite3,'connect',side_effect=track):
                    with self.assertRaises(sqlite3.DatabaseError):engine.db()
                self.assertEqual(len(opened),1)
                with self.assertRaisesRegex(sqlite3.ProgrammingError,'closed database'):
                    opened[0].execute('SELECT 1')
            finally:
                for c in opened:c.close()

    def test_after_failed_open_new_valid_database_is_usable(self):
        with TemporaryDirectory() as d, mock.patch.object(engine,'DB',Path(d)/'next.sqlite'):
            engine.DB.write_bytes(b'broken SQLite')
            with self.assertRaises(sqlite3.DatabaseError):engine.db()
            engine.DB.unlink()
            with closing(engine.db()) as c:
                self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0],'ok')
                self.assertEqual(c.execute('SELECT count(*) FROM clips').fetchone()[0],0)
