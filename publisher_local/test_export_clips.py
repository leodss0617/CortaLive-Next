import importlib.util
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[1]/'scripts'/'export-clips.py'
spec=importlib.util.spec_from_file_location('cortalive_export_clips',SCRIPT)
export=importlib.util.module_from_spec(spec);spec.loader.exec_module(export)

class ExportClipsTests(unittest.TestCase):
    def test_export_registry_makes_second_run_idempotent_and_tombstone_prevents_reexport(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);data=root/'data';source=data/'clips';source.mkdir(parents=True)
            gallery=root/'gallery';ident='a'*32;(source/f'{ident}.mp4').write_bytes(b'x'*5000)
            with sqlite3.connect(data/'next.sqlite3') as db:
                db.execute('CREATE TABLE clips(id TEXT,title TEXT)');db.execute('INSERT INTO clips VALUES(?,?)',(ident,'Title'))
            with patch.dict(os.environ,{'CORTALIVE_DATA':str(data),'CORTALIVE_EXPORT_DIR':str(gallery)}):
                self.assertEqual(export.run(),0);self.assertEqual(export.run(),0)
                output=next(gallery.glob('*.mp4'));self.assertEqual(output.stat().st_size,5000)
                with sqlite3.connect(data/'next.sqlite3') as db:
                    db.execute('INSERT INTO cortalive_clip_tombstones VALUES(?,?)',(ident,1));db.execute('DELETE FROM clips WHERE id=?',(ident,))
                self.assertEqual(export.run(),0);self.assertTrue(output.exists())

    def test_unregistered_gallery_collision_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);data=root/'data';source=data/'clips';source.mkdir(parents=True)
            gallery=root/'gallery';gallery.mkdir();ident='b'*32;(source/f'{ident}.mp4').write_bytes(b'x'*5000)
            collision=gallery/f'Title-{ident[:12]}.mp4';collision.write_bytes(b'user-owned')
            with sqlite3.connect(data/'next.sqlite3') as db:
                db.execute('CREATE TABLE clips(id TEXT,title TEXT)');db.execute('INSERT INTO clips VALUES(?,?)',(ident,'Title'))
            with patch.dict(os.environ,{'CORTALIVE_DATA':str(data),'CORTALIVE_EXPORT_DIR':str(gallery)}):
                self.assertEqual(export.run(),0)
            self.assertEqual(collision.read_bytes(),b'user-owned')

if __name__=='__main__':unittest.main()
