"""Restore evidence from the EXACT exported file; never manufacture timestamps."""
import hashlib,json,os,re,sqlite3
from pathlib import Path
from .clip_variants import speech_lines

def repair(root,proof,title=None,expected_title=None):
    root=Path(root);cid=proof.get('clip_id','')
    if not re.fullmatch('[a-f0-9]{32}',cid):return False
    file=root/'clips'/(cid+'.mp4')
    if file.is_symlink() or not file.is_file():return False
    with file.open('rb') as f:
        before=os.fstat(f.fileno()); sha=hashlib.file_digest(f,'sha256').hexdigest();after=os.fstat(f.fileno())
    identity=lambda st:(st.st_ino,st.st_size,st.st_mtime_ns)
    if identity(before)!=identity(after) or identity(after)!=(proof['inode'],proof['size'],proof['mtime_ns']) or sha!=proof['sha256']:return False
    if title is not None and (not isinstance(title,str) or not 1<=len(title)<=150 or not isinstance(expected_title,str)):return False
    with sqlite3.connect(root/'next.sqlite3',timeout=5) as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT c.duration,c.title,c.filename,c.editorial_state,o.manifest FROM clips c JOIN clip_originals o ON o.clip_id=c.id WHERE c.id=?',(cid,)).fetchone()
        if not row or row[2]!=file.name or row[0]!=proof['duration'] or identity(file.stat())!=identity(after):return False
        if hashlib.sha256(row[4].encode()).hexdigest()!=proof['manifest_sha256']:return False
        m=json.loads(row[4])
        if m.get('variant_speech'):return False
        lines=speech_lines(proof['speech'],row[0])
        if len(lines)<2 or len(lines)!=len(proof['speech']):return False
        m['variant_speech']=lines
        m['timed_speech_repair']={'sha256':sha,'provenance':'local-asr-final-mp4-v1','spans':len(lines)}
        if title is not None and row[1]!=expected_title:return False
        n=db.execute('UPDATE clip_originals SET manifest=? WHERE clip_id=? AND manifest=?',(json.dumps(m,ensure_ascii=False),cid,row[4])).rowcount
        if n!=1:raise RuntimeError('manifest changed')
        if title is not None:db.execute('UPDATE clips SET title=? WHERE id=? AND title=?',(title,cid,expected_title))
        if row[3]=='PENDING':db.execute("UPDATE clips SET editorial_reviewed_at=0,editorial_reason='Transcrição com tempos recuperada; avaliação pendente' WHERE id=? AND editorial_state='PENDING'",(cid,))
    return True
