"""Opt-in, visibly identified chat automation for explicitly authorized monitors only."""
from __future__ import annotations
import datetime, json, os, re, tempfile, threading,time
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

INTERVAL=900
LOCK=threading.RLock()
GREETINGS=('🤖 Bom dia, pessoal!','🤖 Boa tarde, pessoal!','🤖 Boa noite, pessoal!')
CONTEXT={
 'game':'🤖 Novo momento de jogo registrado!',
 'reaction':'🤖 Novo momento de reação registrado!',
 'talk':'🤖 Novo trecho de conversa registrado!',
}
SAFE_MESSAGES=frozenset(GREETINGS+tuple(CONTEXT.values()))
def slug_url(url):
 try:
  p=urlsplit(url)
  if p.scheme=='https' and p.hostname in ('kick.com','www.kick.com') and not p.username and not p.password and p.port in (None,443):
   m=re.fullmatch(r'/([a-z0-9_-]{1,25})/?',p.path.lower())
   return m.group(1) if m else None
 except (TypeError,ValueError,AttributeError):pass
 return None
def monitored(snapshot,allowed):
 if snapshot.get('engine_online') is not True:return {}
 channels={slug_url(c.get('url')):c for c in snapshot.get('channels',[]) if c.get('platform')=='kick' and c.get('enabled') in (1,True)}
 out={}
 for job in snapshot.get('jobs',[]):
  slug=slug_url(job.get('url'))
  ch=channels.get(slug)
  if (slug in allowed and ch and ch.get('id')==allowed[slug] and job.get('platform')=='kick'
      and job.get('state')=='CAPTURING' and not job.get('stop') and not job.get('pause_requested')
      and re.fullmatch('[a-f0-9]{32}',str(job.get('id','')))):
   out[slug]=job['id']
 return out
def proposal(now,row,job,clips):
 if now<max(float(row.get('next_at',0)),float(row.get('last_at',0))+INTERVAL):return None
 dt=datetime.datetime.fromtimestamp(now,ZoneInfo('America/Fortaleza'))
 day=dt.date().isoformat()
 if row.get('greet_day')!=day:
  hour=dt.hour
  return dict(text=GREETINGS[0 if 5<=hour<12 else 1 if 12<=hour<18 else 2],day=day,clip=None)
 # A delivered cut is evidence of that recorded moment, not a claim about what is happening now.
 # No generic chatter, promotion, provocative replies, or text copied from untrusted titles.
 for clip in sorted(clips,key=lambda c:float(c.get('created') or 0),reverse=True):
  if (clip.get('job_id')!='hybrid-vps-'+job or clip.get('source_platform')!='kick'
      or clip.get('id')==row.get('last_clip') or not 0<=now-float(clip.get('created') or 0)<=900):continue
  title=str(clip.get('title','')).casefold()
  category=('game' if re.search(r'\b(jogada|partida|gol|golaço|jogo)\b',title) else
            'reaction' if re.search(r'\b(react|reação|reage|reagindo)\b',title) else
            'talk' if re.search(r'\b(conversa|debate|fala|explica)\b',title) else None)
  if not category:continue
  text=CONTEXT[category]
  if text==row.get('last_text'):continue
  if text in row.get('sent_context',[]):continue
  return dict(text=text,day=None,clip=clip['id'])
 return None
def load(root):
 p=Path(root)/'kick-auto.local'
 try:
  fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  with os.fdopen(fd,'r',encoding='utf-8') as f:
   info=os.fstat(f.fileno())
   if info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>32768:return None
   value=json.load(f)
  if not isinstance(value,dict) or not isinstance(value.get('allowed'),dict) or not isinstance(value.get('rows'),dict):return None
  if not isinstance(value.get('account'),str) or not value['account']:return None
  if not 1<=len(value['allowed'])<=3 or any(not re.fullmatch('[a-z0-9_-]{1,25}',k) or not re.fullmatch('[a-f0-9]{32}',v) for k,v in value['allowed'].items()):return None
  return value
 except (OSError,ValueError,TypeError,AttributeError):return None
def save(root,value):
 fd,stage=tempfile.mkstemp(prefix='.kick-auto-',dir=root)
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as f:
   json.dump(value,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
  os.replace(stage,Path(root)/'kick-auto.local')
 finally:
  Path(stage).unlink(missing_ok=True)
def public(root):
 with LOCK:
  cfg=load(root)
  if not cfg:return {'configured':False,'channels':[]}
  return {'configured':True,'interval':15,'channels':[{'channel':k,'enabled':cfg['rows'].get(k,{}).get('enabled') is True,
     'last_at':cfg['rows'].get(k,{}).get('sent_at'),'status':cfg['rows'].get(k,{}).get('status','Aguardando live autorizada')} for k in cfg['allowed']]}
def configure(root,body,account):
 if not isinstance(body,dict) or set(body)!={'channel','enabled'} or type(body['enabled']) is not bool:return 400,{'error':'Opção inválida.'}
 with LOCK:
  cfg=load(root)
  if not cfg:return 409,{'error':'Nenhum canal autorizado para envio automático.'}
  slug=body['channel']
  if not isinstance(slug,str) or (slug not in cfg['allowed'] and slug!='all'):return 403,{'error':'Canal não autorizado.'}
  if body['enabled'] and (account.get('name')!=cfg['account'] or not account.get('chat_enabled')):return 403,{'error':'Conecte a mesma conta da Kick com autorização de escrita.'}
  keys=list(cfg['allowed']) if slug=='all' else [slug]
  for k in keys:
   row=cfg['rows'].setdefault(k,{})
   row.update(enabled=body['enabled'],status='Aguardando live autorizada' if body['enabled'] else 'Desativado')
   if body['enabled']:row['next_at']=max(time.time()+INTERVAL,float(row.get('next_at',0)))
  save(root,cfg)
  return 200,public(root)
def tick(root,snapshot,clips,account,send,clock=time.time):
 now=clock()
 with LOCK:
  cfg=load(root)
  if not cfg:return
  active=monitored(snapshot,cfg['allowed'])
  if now-float(cfg.get('last_global',0))<60:return
  for slug,job in active.items():
   row=cfg['rows'].get(slug,{})
   if row.get('enabled') is not True:continue
   if row.get('job')!=job:
    row=dict(row,job=job,last_clip=None,last_text=None,sent_context=[])
   p=proposal(now,row,job,clips)
   if not p:continue
   # Resolve current account only when an actual permitted message is due.
   session=account()
   if session.get('name')!=cfg['account'] or session.get('chat_enabled') is not True:
    row.update(enabled=False,status='Conta desconectada ou diferente; reative manualmente.')
    cfg['rows'][slug]=row;save(root,cfg);continue
   # Reserve before the POST: crash/unknown result cannot trigger duplicate sends.
   row.update(last_at=now,next_at=now+INTERVAL,last_text=p['text'],status='Enviando mensagem identificada')
   if p['day']:row['greet_day']=p['day']
   if p['clip']:
    row['last_clip']=p['clip'];row['sent_context']=(row.get('sent_context',[])+[p['text']])[-3:]
   cfg['rows'][slug]=row;cfg['last_global']=now;save(root,cfg)
   try:code,result=send(slug,p['text'],cfg['account'])
   except Exception:code,result=503,{}
   if code==200 and result.get('sent') is True:
    row.update(sent_at=now,status='Mensagem automática confirmada')
   else:
    row.update(enabled=False,status='Envio não confirmado; pausado para evitar repetição.')
   save(root,cfg)
   return
def run(root,query):
 from . import kick_oauth,vps_control
 while (Path(root)/'vps-receiver-only.enabled').is_file():
  try:
   # Existing paired-engine status, never start monitoring from chat automation.
   snapshot=vps_control.status({})
   clips=query("SELECT id,job_id,source_platform,title,created FROM clips WHERE source_platform='kick' AND created>? ORDER BY created DESC LIMIT 50",(time.time()-900,))
   def account():
    kick_oauth.session.restore(kick_oauth.settings(root),root)
    return kick_oauth.session.status()
   def send(slug,text,name):
    return kick_oauth.session.send_chat(slug,text,automatic=True,expected_account=name)
   tick(root,snapshot,clips,account,send)
  except Exception:
   # fail closed, no network write on invalid state; do not expose secrets.
   pass
  time.sleep(30)
