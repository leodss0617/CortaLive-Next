"""Bounded local OCR fallback; visual evidence is not a speech transcript."""
import csv
import io
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path

RULES = (
    (r'\bpessoa local\b.{0,100}\bquem e voce\b', 'Pessoa local questiona a presença do personagem', '#Encontro'),
    (r'\b(?:me|te|nos) querem no grupo\b', 'Um convite para o grupo? 👀', '#Grupo'),
    (r'\b(?:esperando|aguardando) a ligacao\b', 'À espera de uma ligação 📱', '#Missao'),
    (r'\b(?:esperar|aguardar)\s+(?:o\s+|a\s+)?[a-z]+\s+ligar\b', 'À espera de uma ligação 📱', '#Missao'),
    (r'\b(?:missao concluida|objetivo concluido)\b', 'Missão concluída? 🎮', '#Missao'),
    (r'\b(?:missao falhou|falha na missao)\b', 'Falha na missão? 🎮', '#Missao'),
)

def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(c))

def extract_evidence(tsv):
    """Read confident, spatially adjacent words; never join separate frames."""
    lines = {}
    for r in csv.DictReader(io.StringIO(tsv), delimiter='\t'):
        try:
            if r['level']!='5' or float(r['conf'])<85:continue
            word=r['text'].strip()
            if not re.search(r'[A-Za-zÀ-ÿ]',word):continue
            key=tuple(r[k] for k in ('page_num','block_num','par_num','line_num'))
            lines.setdefault(key,[]).append((int(r['left']),int(r['top']),int(r['width']),int(r['height']),word))
        except (KeyError,ValueError,TypeError,AttributeError):continue
    groups=[]
    for words in lines.values():
        words.sort()
        x=min(w[0] for w in words); y=min(w[1] for w in words)
        right=max(w[0]+w[2] for w in words); h=max(w[3] for w in words)
        phrase=' '.join(w[4] for w in words)
        if len(phrase)>=3:groups.append((x,y,right,h,phrase))
    groups.sort(key=lambda g:g[1])
    candidates=[]
    for i,g in enumerate(groups):
        phrase=g[4]; last=g
        candidates.append(phrase)
        for nxt in groups[i+1:]:
            if nxt[1]-last[1]>max(42,3*last[3]):break
            if nxt[1]<=last[1] or abs(nxt[0]-g[0])>max(24,g[3]*2):continue
            phrase+=' '+nxt[4];last=nxt;candidates.append(phrase)
            if len(phrase)>240:break
    for pattern,title,tag in RULES:
        for phrase in candidates:
            match=re.search(pattern,norm(phrase))
            if match:
                # Do not reinterpret explicit negation as a positive event.
                prefix=norm(phrase)[:match.start()]
                if re.search(r'\b(?:nao|nunca|nem)\s*$',prefix):continue
                if any(re.search(r'\b(?:nao|nunca|nem)\s+'+pattern[2:],norm(other)) for other in candidates):continue
                return {'title':title,'tag':tag,'evidence':phrase[:240]}
    return None

def model_dir(q):
    return q.home/'models'/'tessdata'

def available(q):
    return bool(shutil.which('tesseract') and (model_dir(q)/'por.traineddata').is_file())

def init_visual(q):
    q.db.execute("""CREATE TABLE IF NOT EXISTS context_visual(
        clip_id TEXT PRIMARY KEY,digest TEXT NOT NULL,state TEXT NOT NULL,
        audio_result INTEGER NOT NULL,title TEXT NOT NULL DEFAULT '',
        tag TEXT NOT NULL DEFAULT '',evidence TEXT NOT NULL DEFAULT '')""")
    q.db.commit()

def visual_row(q,row):
    init_visual(q)
    return q.db.execute('SELECT * FROM context_visual WHERE clip_id=? AND digest=?',(row['id'],row['digest'])).fetchone()

def save_visual(q,row,state,audio_result,result=None):
    result=result or {}
    q.db.execute('INSERT OR REPLACE INTO context_visual VALUES(?,?,?,?,?,?,?)',
        (row['id'],row['digest'],state,int(bool(audio_result)),result.get('title',''),result.get('tag',''),result.get('evidence','')))
    q.db.commit()

def inspect_video(video,directory,run,check,progress=lambda a,b:None,tessdata=None,full=False):
    """Sample at most 30 frames; only return text actually detected on screen."""
    # Preserve the original wider scan for normal analysis. The opt-in idle
    # pass samples the subtitle band more densely.
    binary=shutil.which('tesseract')
    if not binary:return None
    with tempfile.TemporaryDirectory(prefix='visual-',dir=directory) as tmp:
        root=Path(tmp)
        vf=('fps=1/5,crop=iw:ih*0.16:0:ih*0.76,scale=1440:-2' if full else
            'fps=1/10,crop=iw:ih*0.34:0:ih*0.59,scale=1440:-2')
        run(['nice','-n','15','ffmpeg','-nostdin','-v','error','-threads','2','-i',str(video),'-vf',vf,'-frames:v','30' if full else '15','-threads','1',str(root/'frame-%02d.png')],120,check)
        frames=sorted(root.glob('frame-*.png'))
        hits=[]
        for index,frame in enumerate(frames):
            check()
            prefix=root/'ocr'
            output=prefix.with_suffix('.tsv')
            output.unlink(missing_ok=True)
            cmd=['nice','-n','15','env','OMP_THREAD_LIMIT=1',binary,str(frame),str(prefix),'-l','por','--psm','11']
            if tessdata:cmd+=['--tessdata-dir',str(tessdata)]
            # Custom tessdata folders contain traineddata, not configs/tsv.
            run(cmd+['-c','tessedit_create_tsv=1'],30,check)
            if not output.is_file():
                raise RuntimeError('Tesseract não gerou TSV; verifique a instalação e o modelo português.')
            result=extract_evidence(output.read_text(encoding='utf-8'))
            progress(index+1,len(frames))
            if result:
                if not full:return result
                hits.append((index,result))
        # Prefer a specific encounter over a generic status, then repeated
        # observations. Never concatenate unrelated subtitles across frames.
        if hits:
            counts={}
            for _,hit in hits:counts[hit['title']]=counts.get(hit['title'],0)+1
            return max(hits,key=lambda item:(item[1]['tag']=='#Encontro',counts[item[1]['title']],item[0]))[1]
    return None
