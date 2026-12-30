"""Bounded no-content health snapshot for the local CortaLive receiver."""
import json, pathlib, shutil, sqlite3, time, os, tempfile, urllib.request, urllib.error, sys
HOME=pathlib.Path.home(); DATA=HOME/'.cortalive-termux'; PUB=HOME/'.cortalive-publisher-local'; TARGET=DATA/'system-health.json'
ROUTES={'receiver':(8766,'/health'),'control':(8788,'/health'),'library':(8766,'/api/clip-library-page'),'studio':(8766,'/api/studio/projects'),'publisher':(8766,'/api/publisher/status'),'kick':(8766,'/api/kick/oauth/status'),'diagnostics':(8766,'/api/diagnostics')}
def request(port,path,token):
 req=urllib.request.Request(f'http://127.0.0.1:{port}{path}',headers={'Authorization':'Bearer '+token} if token and port==8766 else {})
 try:
  with urllib.request.urlopen(req,timeout=10 if path=='/api/publisher/status' else 3) as r:
   raw=r.read(12*1024*1024+1);return r.status,json.loads(raw) if len(raw)<=12*1024*1024 else {}
 except urllib.error.HTTPError as e:return e.code,{}
 except (OSError,ValueError,TypeError):return None,{}
def check():
 d={'at':time.time(),'issues':[],'http':{},'free_gib':round(shutil.disk_usage(DATA).free/2**30,2)}
 try:d['available_ram_mib']=int(next(x for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')).split()[1])//1024
 except (OSError,ValueError,StopIteration):d['available_ram_mib']=None
 if d['free_gib']<12:d['issues'].append('storage_below_studio_reserve')
 try:token=(DATA/'token.txt').read_text().strip()
 except OSError:token=''
 for key,(port,path) in ROUTES.items():
  status,o=request(port,path,token);d['http'][key]=status
  if status!=200:d['issues'].append('api_unavailable:'+key);continue
  if not isinstance(o,dict):d['issues'].append('api_invalid:'+key);continue
  if key=='studio':d['studio_projects']=len(o.get('projects',[]))
  elif key=='library':d['library_total']=o.get('total_clips')
  elif key=='kick':
   d['kick']={k:o.get(k) is True for k in ('configured','connected','chat_enabled')}
   if d['kick']['configured'] and not d['kick']['connected']:d['issues'].append('kick_disconnected')
  elif key=='publisher':
   d['publisher_paused']=o.get('paused') is True;d['context_service']=str(o.get('context_service','unknown'))[:25]
   pending=[r for r in o.get('clips',[]) if isinstance(r,dict) and r.get('state') in ('REVIEW','READY')]
   d['publisher_quality']={'minimum_score':o.get('minimum_score'),'pending':sum(r.get('editorial_state')=='PENDING' for r in pending),'uncertain':sum(r.get('editorial_state')=='UNCERTAIN' for r in pending),'reviewed':sum(r.get('editorial_state')=='REVIEWED' for r in pending),'eligible':sum(r.get('publication_eligible') is True for r in pending)}
  elif key=='diagnostics':
   p=o.get('publisher') or {};d['vps_online']=(o.get('render') or {}).get('engine_online');d['publisher']={k:p.get(k) for k in ('available','sender','context','paused','review_available','review_missing','queued')}
   if p.get('review_missing',0):d['issues'].append('publisher_review_missing')
   if p.get('queued',0) and p.get('sender')=='offline' and not p.get('paused'):d['issues'].append('publisher_queue_offline')
 try:
  with sqlite3.connect((DATA/'next.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=2) as c:
   d['db_ok']=c.execute('pragma quick_check(1)').fetchone()[0]=='ok';d['clip_rows']=c.execute('select count(*) from clips').fetchone()[0];d['receipts']=c.execute('select count(*) from vps_delivery_receipts').fetchone()[0];d['receipt_outbox']=c.execute('select count(*) from single_story_receipts_outbox').fetchone()[0];d['recent_receipts']=[{'id':i,'size':size,'received':received} for i,size,received in c.execute('select id,size,received from vps_delivery_receipts order by received desc limit 4')];d['recent_clips']=[{'id':i,'created':created,'physical':(DATA/'clips'/name).is_file() if pathlib.Path(name).name==name else False} for i,name,created in c.execute('select id,filename,created from clips order by created desc limit 4')]
   if not d['db_ok']:d['issues'].append('database_check_failed')
 except (OSError,sqlite3.Error,ValueError,TypeError):d['db_ok']=False;d['issues'].append('database_unavailable')
 try:
  with sqlite3.connect((PUB/'queue.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=2) as c:
   d['publication_states']=dict(c.execute('select state,count(*) from zernio_submissions group by state'));d['recent_hybrid_errors']=c.execute("select count(*) from hybrid_events where state in ('FAILED','RETRY') and updated>?",(time.time()-3600,)).fetchone()[0]
 except (OSError,sqlite3.Error):d['issues'].append('publisher_db_unavailable')
 return d
if __name__=='__main__':
 d=check();print(json.dumps(d,separators=(',',':')))
 if '--check' not in sys.argv:
  with tempfile.NamedTemporaryFile(dir=DATA,mode='w',delete=False) as f:json.dump(d,f,separators=(',',':'));tmp=f.name
  os.replace(tmp,TARGET)
