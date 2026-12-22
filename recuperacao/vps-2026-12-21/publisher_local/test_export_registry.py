import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from publisher_local.export_registry import ensure_schema, register_export, remove_export


class ExportRegistryTests(unittest.TestCase):
    def test_deletes_only_registered_copy_with_matching_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);gallery=root/'gallery';gallery.mkdir();db=sqlite3.connect(root/'next.sqlite3')
            ensure_schema(db);managed=gallery/'owned.mp4';managed.write_bytes(b'managed synthetic media')
            register_export(db,'a'*32,managed,hashlib.sha256(managed.read_bytes()).hexdigest())
            unrelated=gallery/'unrelated.mp4';unrelated.write_bytes(b'user media')
            self.assertTrue(remove_export(db,'a'*32,gallery))
            self.assertFalse(managed.exists());self.assertTrue(unrelated.exists())
            db.close()

    def test_modified_or_unregistered_file_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);gallery=root/'gallery';gallery.mkdir();db=sqlite3.connect(root/'next.sqlite3')
            ensure_schema(db);managed=gallery/'changed.mp4';managed.write_bytes(b'original')
            register_export(db,'b'*32,managed,hashlib.sha256(b'original').hexdigest())
            managed.write_bytes(b'user changed this')
            self.assertFalse(remove_export(db,'b'*32,gallery))
            self.assertEqual(managed.read_bytes(),b'user changed this')
            unregistered=gallery/'unregistered.mp4';unregistered.write_bytes(b'user file')
            self.assertIsNone(remove_export(db,'c'*32,gallery));self.assertTrue(unregistered.exists())
            db.close()


if __name__=='__main__':unittest.main()
