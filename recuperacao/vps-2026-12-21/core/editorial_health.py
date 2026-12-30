import json,sqlite3,time,os
from pathlib import Path
root=Path('/var/lib/cortalive')
with sqlite3.connect((root/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
    counts=dict(db.execute("SELECT coalesce(editorial_state,'PENDING'),count(*) FROM clips GROUP BY editorial_state"))
    eligible=db.execute("SELECT count(*) FROM clips WHERE editorial_state='REVIEWED' AND editorial_version='editorial-frames-speech-v1' AND editorial_score>85").fetchone()[0]
    rated=db.execute("SELECT count(*) FROM clips WHERE editorial_score IS NOT NULL").fetchone()[0]
    latest=db.execute("SELECT max(editorial_reviewed_at) FROM clips WHERE editorial_score IS NOT NULL").fetchone()[0]
out={'at':time.time(),'counts':counts,'rated':rated,'eligible':eligible,'last_grade_at':latest}
p=root/'editorial-health.json';tmp=p.with_suffix('.tmp')
tmp.write_text(json.dumps(out));os.replace(tmp,p)
