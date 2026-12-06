"""Reclaim unreferenced capture blocks after a Termux session closes."""
import fcntl
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

root = Path.home() / '.cortalive-termux'

def clean():
    request = Request('http://127.0.0.1:8766/api/status', headers={
        'Authorization': 'Bearer ' + (root / 'token.txt').read_text().strip()})
    with urlopen(request, timeout=15) as response:
        queue = json.load(response)['render']
    busy = {row.get('job_id') for row in [queue['current'], queue['remote'], *queue['tasks']]}
    db = sqlite3.connect((root / 'next.sqlite3').as_uri() + '?mode=ro', uri=True)
    pub = sqlite3.connect((Path.home() / '.cortalive-publisher-local/queue.sqlite3').as_uri() + '?mode=ro', uri=True)
    protected = set()
    try:
        for connection, query in [
            (db, 'SELECT manifest FROM clip_originals'),
            (pub, """SELECT source_manifest_json FROM hybrid_events WHERE state NOT IN ('DONE','CANCELLED','STALE','UNAVAILABLE') AND source_manifest_json IS NOT NULL AND source_manifest_json<>''""")]:
            for (raw,) in connection.execute(query):
                protected.update(Path(item['path']).resolve() for item in json.loads(raw).get('files', []))
        for manifest in (root / 'remote-outgoing').glob('*/concat.txt'):
            for line in manifest.read_text().splitlines():
                protected.add(Path(line.removeprefix("file '").removesuffix("'")).resolve())
        jobs = db.execute("""SELECT id FROM jobs WHERE state IN ('STOPPED','DONE') AND updated < ?
            AND id NOT IN (SELECT job_id FROM marks WHERE status IN ('pending','rendering'))
            AND id NOT IN (SELECT job_id FROM clip_edits WHERE state IN ('pending','rendering'))""", (time.time()-900,)).fetchall()
        count = size = 0
        for (jid,) in jobs:
            if jid in busy or not re.fullmatch('[0-9a-f]{32}', jid):continue
            folder = root / 'sessions' / jid
            if folder.is_symlink() or (folder/'story-resume.json').exists():continue
            backlog = folder/'render-backlog.json'
            if backlog.exists():
                for task in json.loads(backlog.read_text())['tasks']:
                    protected.update(Path(name).resolve() for name in task['files'])
            for p in folder.glob('connection_*/seg_*.ts'):
                if p.parent.is_symlink() or p.is_symlink() or p.resolve() in protected:continue
                st = p.stat()
                if st.st_mtime > time.time()-900:continue
                p.unlink()
                count += 1
                size += st.st_size
        print('removed',count,'GiB',round(size/2**30,2),flush=True)
    finally:
        db.close()
        pub.close()

if __name__ == '__main__':
    lock = (root/'retention.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    while True:
        try:clean()
        except Exception as error:print(type(error).__name__,str(error)[:120],flush=True)
        if '--watch' not in sys.argv:break
        time.sleep(900)
