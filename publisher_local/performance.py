import sqlite3,time,math
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from publisher_local.zernio_send import request,get_key

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS performance_samples(
      clip_id TEXT, horizon INTEGER, sampled REAL, published REAL, streamer TEXT,
      platform TEXT, duration REAL, score REAL, views INTEGER, likes INTEGER,
      comments INTEGER, shares INTEGER, completion REAL, promoted INTEGER,
      PRIMARY KEY(clip_id,horizon))""")
    db.execute("CREATE TABLE IF NOT EXISTS performance_meta(key TEXT PRIMARY KEY,value TEXT)")
    db.commit()

def number(v):
    return int(v) if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>=0 else None

def url_id(u):
    try:
        p=urlsplit(u or '')
        if p.hostname not in ('www.tiktok.com','tiktok.com'):return ''
        parts=p.path.split('/')
        if len(parts)>=4 and parts[2]=='video' and parts[3].isdigit():return parts[3]
    except ValueError:pass
    return ''

def collect(q,now=None,fetch=None):
    now=time.time() if now is None else now
    init(q.db)
    last=q.db.execute("SELECT value FROM performance_meta WHERE key='attempt'").fetchone()
    if last and now-float(last[0])<3600:return 0
    q.db.execute("INSERT OR REPLACE INTO performance_meta VALUES('attempt',?)",(str(now),));q.db.commit()
    fetch=fetch or (lambda:request(get_key(),'/analytics?platform=tiktok&limit=100'))
    data=fetch()
    rows=q.db.execute("""SELECT c.id,c.source_name,c.source_platform,c.duration,c.score,z.remote_id,z.post_url
      FROM clips c JOIN zernio_submissions z ON z.clip_id=c.id WHERE z.state='PUBLISHED'""").fetchall()
    byid={str(r[5]):r for r in rows if r[5]}
    byurl={url_id(r[6]):r for r in rows if url_id(r[6])}
    count=0
    for p in data.get('posts',[]):
        if p.get('platform')!='tiktok' or p.get('status')!='published':continue
        row=byid.get(str(p.get('latePostId'))) or byid.get(str(p.get('_id'))) or byurl.get(url_id(p.get('platformPostUrl')))
        if not row:continue
        try:published=datetime.fromisoformat(p['publishedAt'].replace('Z','+00:00')).timestamp()
        except (KeyError,ValueError,TypeError):continue
        age=(now-published)/3600
        if age<24:continue
        horizon=24 if age<48 else 48 if age<72 else 72 if age<96 else 0
        m=p.get('analytics') or {};v=number(m.get('views'));l=number(m.get('likes'));c=number(m.get('comments'));s=number(m.get('shares'))
        if None in (v,l,c,s):continue
        completion=m.get('completionRate')
        if not isinstance(completion,(int,float)) or isinstance(completion,bool) or not 0<=completion<=1:completion=None
        ad=1 if p.get('isAd') is True else 0 if p.get('isAd') is False else None
        q.db.execute("INSERT OR REPLACE INTO performance_samples VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(row[0],horizon,now,published,row[1],row[2],row[3],row[4],v,l,c,s,completion,ad));count+=1
    q.db.execute("INSERT OR REPLACE INTO performance_meta VALUES('success',?)",(str(now),));q.db.commit()
    return count

def priority(path,streamer,platform,score):
    # Only comparable 72h non-ad-labelled snapshots; conservative prior.
    try:
        with sqlite3.connect('file:'+str(Path(path))+'?mode=ro',uri=True,timeout=.15) as db:
            rows=db.execute("""SELECT streamer,platform,score,views,likes,comments,shares
                FROM performance_samples WHERE horizon=72 AND promoted=0 AND views>=100
                AND sampled>=?""",(time.time()-90*86400,)).fetchall()
        def value(r):return min(.25,(r[4]+2*r[5]+3*r[6])/r[3])
        subset=[value(r) for r in rows if r[0]==streamer and r[1]==platform and abs(r[2]-score)<=10]
        if len(rows)<10 or len(subset)<3:return 0.
        baseline=sum(map(value,rows))/len(rows)
        return max(-.25,min(.25,(sum(subset)/len(subset)-baseline)*4*len(subset)/(len(subset)+10)))
    except (sqlite3.Error,OSError,ValueError,TypeError):return 0.

