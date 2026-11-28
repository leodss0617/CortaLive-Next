"""Free-tier-only Gemini REST client for the local CortaLive publisher."""
import http.client, json, math, os, re, secrets, ssl, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit

HOST='generativelanguage.googleapis.com'; API_ROOT='/v1beta'; UPLOAD_ROOT='/upload/v1beta/files'
MODEL_ALLOWLIST=('gemini-2.5-flash-lite',); MAX_RESPONSE=8*1024*1024; CHUNK=256*1024; UPLOAD_BYTES_PER_SECOND=512*1024; TIMEOUT=30
AI_STUDIO_LIMITS='https://aistudio.google.com/rate-limit'; PRIVACY_URL='https://ai.google.dev/gemini-api/terms'
RESPONSE_SCHEMA={'type':'OBJECT','properties':{
 'titles':{'type':'ARRAY','items':{'type':'STRING'},'minItems':3,'maxItems':3},'best_title_index':{'type':'INTEGER','minimum':0,'maximum':2},
 'caption':{'type':'STRING'},'hashtags':{'type':'ARRAY','items':{'type':'STRING'},'minItems':5,'maxItems':5},'description':{'type':'STRING'},
 'quality_score':{'type':'INTEGER','minimum':0,'maximum':100},'engagement_score':{'type':'INTEGER','minimum':0,'maximum':100},'category':{'type':'STRING'},'main_subject':{'type':'STRING'},'summary':{'type':'STRING'},
 'start_seconds':{'type':'NUMBER','minimum':0},'end_seconds':{'type':'NUMBER','minimum':0},'cut_incomplete':{'type':'BOOLEAN'},'speaker_distinction':{'type':'STRING','enum':['discernible','uncertain']},
 'evidence':{'type':'ARRAY','items':{'type':'OBJECT','properties':{'start_seconds':{'type':'NUMBER','minimum':0},'end_seconds':{'type':'NUMBER','minimum':0},'text':{'type':'STRING'},'confidence':{'type':'NUMBER','minimum':0,'maximum':1}},'required':['start_seconds','end_seconds','text','confidence']}},
 'continuity_candidate_ids':{'type':'ARRAY','items':{'type':'STRING'},'maxItems':3},'continuity_confidence':{'type':'NUMBER','minimum':0,'maximum':1},'continuity_reason':{'type':'STRING'}},
 'required':['titles','best_title_index','caption','hashtags','description','quality_score','engagement_score','category','main_subject','summary','start_seconds','end_seconds','cut_incomplete','speaker_distinction','evidence','continuity_candidate_ids','continuity_confidence','continuity_reason']}

class GeminiError(RuntimeError):
 def __init__(self,code='INTEGRATION_UNAVAILABLE',retry_after=None): super().__init__(code); self.code=code; self.retry_after=retry_after

def secret_path(home=None): return Path(home or (Path.home()/'.cortalive-publisher-local'))/'gemini-private.json'
def instance_id(home=None):
 p=Path(home or (Path.home()/'.cortalive-publisher-local'))/'gemini-instance-id';
 if p.parent.is_symlink():raise GeminiError('PRIVATE_CONFIG_PERMISSIONS')
 p.parent.mkdir(mode=0o700,parents=True,exist_ok=True); os.chmod(p.parent,0o700)
 try:
  value=p.read_text().strip()
  if re.fullmatch(r'[0-9a-f]{32}',value) and p.stat().st_mode&0o077==0:return value
 except OSError: pass
 value=secrets.token_hex(16); fd,tmp=tempfile.mkstemp(prefix='.gemini-id-',dir=p.parent)
 try:
  with os.fdopen(fd,'w') as f: os.fchmod(f.fileno(),0o600); f.write(value); f.flush(); os.fsync(f.fileno())
  os.replace(tmp,p); os.chmod(p,0o600)
 finally:
  try:os.unlink(tmp)
  except FileNotFoundError:pass
 return value
def _read_secret(home=None):
 p=secret_path(home)
 try:
  if p.parent.is_symlink() or p.is_symlink() or p.stat().st_mode&0o077: raise GeminiError('PRIVATE_CONFIG_PERMISSIONS')
  x=json.loads(p.read_text(encoding='utf-8')); k=x.get('api_key')
  if not isinstance(k,str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,256}',k): raise GeminiError('KEY_NOT_CONFIGURED')
  return x
 except FileNotFoundError: raise GeminiError('KEY_NOT_CONFIGURED')
 except (OSError,ValueError,TypeError): raise GeminiError('PRIVATE_CONFIG_UNAVAILABLE')
def public_status(home=None):
 try:
  x=_read_secret(home); return {'configured':True,'enabled':x.get('enabled') is True,'free_project_confirmed':x.get('free_project_confirmed') is True,'google_media_consent':x.get('google_media_consent') is True,'model':x.get('model') if x.get('model') in MODEL_ALLOWLIST else None,'key_masked':'••••'+x['api_key'][-4:],'quota':{'rpm':x.get('rpm'),'tpm':x.get('tpm'),'rpd':x.get('rpd'),'source':'user_entered'},'daily_goal':x.get('daily_goal',25),'upload_kib_per_second':x.get('upload_kib_per_second',512),'limits_url':AI_STUDIO_LIMITS,'privacy_url':PRIVACY_URL}
 except GeminiError: return {'configured':False,'enabled':False,'free_project_confirmed':False,'google_media_consent':False,'model':None,'key_masked':None,'quota':{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'},'daily_goal':25,'upload_kib_per_second':512,'limits_url':AI_STUDIO_LIMITS,'privacy_url':PRIVACY_URL}
def save_settings(payload,home=None):
 if not isinstance(payload,dict): raise ValueError('Configuração inválida')
 current={}
 try: current=_read_secret(home)
 except GeminiError as e:
  if e.code!='KEY_NOT_CONFIGURED': raise ValueError('Configuração local indisponível')
 if payload.get('remove_key') is True: secret_path(home).unlink(missing_ok=True); return public_status(home)
 key=payload.get('api_key')
 if key in (None,''): key=current.get('api_key')
 if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,256}',key): raise ValueError('Informe uma chave válida no campo protegido')
 enabled=payload.get('enabled') is True; free=payload.get('free_project_confirmed') is True; consent=payload.get('google_media_consent') is True
 if enabled and not (free and consent): raise ValueError('Confirme projeto sem Cloud Billing e envio de mídia ao Google')
 model=payload.get('model',current.get('model',MODEL_ALLOWLIST[0]))
 if model not in MODEL_ALLOWLIST: raise ValueError('Modelo não está na allowlist multimodal gratuita')
 goal=payload.get('daily_goal',current.get('daily_goal',25))
 if type(goal) is not int or goal not in (25,50,100): raise ValueError('Meta diária inválida')
 quota={}
 for name,high in (('rpm',10000),('tpm',100000000),('rpd',1000000)):
  v=payload.get(name,current.get(name))
  if v in ('',None): v=None
  elif type(v) is not int or not 1<=v<=high: raise ValueError('Limite informado inválido')
  quota[name]=v
 if enabled and any(quota[n] is None for n in ('rpm','tpm','rpd')): raise ValueError('Informe RPM, TPM e RPD verificados no AI Studio para ativar')
 speed=payload.get('upload_kib_per_second',current.get('upload_kib_per_second',512))
 if type(speed) is not int or speed not in (512,768,1024,1536,2048): raise ValueError('Banda de upload inválida')
 obj={'api_key':key,'enabled':enabled,'free_project_confirmed':free,'google_media_consent':consent,'model':model,'daily_goal':goal,'upload_kib_per_second':speed,**quota}
 p=secret_path(home)
 if p.parent.is_symlink() or p.is_symlink():raise ValueError('Caminho de configuração simbólico não permitido')
 p.parent.mkdir(mode=0o700,parents=True,exist_ok=True); os.chmod(p.parent,0o700); fd,tmp=tempfile.mkstemp(prefix='.gemini-',dir=p.parent)
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as f: os.fchmod(f.fileno(),0o600); json.dump(obj,f,separators=(',',':')); f.flush(); os.fsync(f.fileno())
  os.replace(tmp,p); os.chmod(p,0o600)
 finally:
  try: os.unlink(tmp)
  except FileNotFoundError: pass
 return public_status(home)
def _connection(): return http.client.HTTPSConnection(HOST,timeout=TIMEOUT,context=ssl.create_default_context())
def _response(conn,limit=MAX_RESPONSE):
 r=conn.getresponse()
 if r.status==204: return {}
 if r.status>=400:
  retry=r.getheader('Retry-After'); code='RATE_LIMITED' if r.status==429 else 'AUTH_OR_PERMISSION' if r.status in (401,403) else 'NOT_FOUND' if r.status==404 else 'REMOTE_ERROR'; raise GeminiError(code,retry[:40] if retry else None)
 size=r.getheader('Content-Length')
 if size and int(size)>limit: raise GeminiError('RESPONSE_TOO_LARGE')
 data=r.read(limit+1)
 if len(data)>limit: raise GeminiError('RESPONSE_TOO_LARGE')
 try: return json.loads(data.decode('utf-8'))
 except (UnicodeError,ValueError): raise GeminiError('INVALID_REMOTE_RESPONSE')
def _json_request(method,path,key,payload=None):
 if not path.startswith('/') or path.startswith('//') or '\r' in path or '\n' in path: raise GeminiError('INVALID_ENDPOINT')
 c=_connection(); h={'x-goog-api-key':key,'Accept':'application/json'}; body=None
 if payload is not None: body=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode(); h['Content-Type']='application/json'
 try:
  c.request(method,path,body=body,headers=h)
  try:return _response(c)
  except GeminiError as e:
   if e.code=='NOT_FOUND' and path.startswith(API_ROOT+'/files/'):
    raise GeminiError('REMOTE_FILE_NOT_FOUND')
   if e.code=='NOT_FOUND' and method=='POST' and ':generateContent' in path:
    raise GeminiError('GENERATION_RESOURCE_NOT_FOUND')
   raise
 except (OSError,http.client.HTTPException,ssl.SSLError): raise GeminiError('NETWORK_ERROR')
 finally: c.close()
def list_models(home=None):
 x=_read_secret(home); result=_json_request('GET',API_ROOT+'/models?pageSize=100',x['api_key']); models=[m for m in result.get('models',[]) if isinstance(m,dict)]
 returned={m.get('name','').removeprefix('models/'):set(m.get('supportedGenerationMethods',[])) for m in models}; compatible=[n for n in MODEL_ALLOWLIST if 'generateContent' in returned.get(n,set())]
 return {'models':compatible,'compatible':bool(compatible)}
def _session_path(url):
 try:
  p=urlsplit(url)
  if p.scheme!='https' or p.hostname!=HOST or p.port not in (None,443) or p.username or p.password or not p.path.startswith('/upload/') or p.fragment: raise GeminiError('INVALID_UPLOAD_SESSION')
  return p.path+(('?'+p.query) if p.query else '')
 except ValueError: raise GeminiError('INVALID_UPLOAD_SESSION')
def upload_video(path,home=None,display_name=None,bytes_per_second=None,check=None):
 x=_read_secret(home); f=Path(path)
 if f.is_symlink() or not f.is_file() or f.suffix.lower()!='.mp4': raise GeminiError('INVALID_VIDEO')
 size=f.stat().st_size
 if size<=0 or size>2*1024**3: raise GeminiError('VIDEO_SIZE_UNSUPPORTED')

 if display_name is None: display_name='cortalive-'+instance_id(home)+'-'+str(int(time.time()))
 if not isinstance(display_name,str) or not re.fullmatch(r'cortalive-[0-9a-f]{32}-[A-Za-z0-9_-]{1,100}',display_name): raise GeminiError('INVALID_DISPLAY_NAME')
 c=_connection(); metadata=json.dumps({'file':{'display_name':display_name}},separators=(',',':')).encode()
 try:
  c.request('POST',UPLOAD_ROOT,body=metadata,headers={'x-goog-api-key':x['api_key'],'Content-Type':'application/json','X-Goog-Upload-Protocol':'resumable','X-Goog-Upload-Command':'start','X-Goog-Upload-Header-Content-Length':str(size),'X-Goog-Upload-Header-Content-Type':'video/mp4'})
  r=c.getresponse(); r.read(4096)
  if r.status>=400: raise GeminiError('UPLOAD_START_FAILED')
  location=r.getheader('X-Goog-Upload-URL')
 except (OSError,http.client.HTTPException,ssl.SSLError): raise GeminiError('NETWORK_ERROR')
 finally: c.close()
 if not location: raise GeminiError('UPLOAD_SESSION_MISSING')
 pathq=_session_path(location); c=_connection()
 try:
  c.putrequest('POST',pathq); c.putheader('Content-Type','video/mp4'); c.putheader('Content-Length',str(size)); c.putheader('X-Goog-Upload-Offset','0'); c.putheader('X-Goog-Upload-Command','upload, finalize'); c.endheaders()
  started=time.monotonic(); sent=0; rate=bytes_per_second or UPLOAD_BYTES_PER_SECOND
  if type(rate) is not int or rate<UPLOAD_BYTES_PER_SECOND or rate>4*1024*1024: raise GeminiError('INVALID_UPLOAD_RATE')
  with f.open('rb') as stream:
   while True:
    if check:check()
    b=stream.read(CHUNK)
    if not b: break
    c.send(b); sent+=len(b)
    wait_for=sent/rate-(time.monotonic()-started)
    while wait_for>0:
     if check:check()
     time.sleep(min(wait_for,1.0))
     wait_for=sent/rate-(time.monotonic()-started)
  return _response(c)
 except (OSError,http.client.HTTPException,ssl.SSLError): raise GeminiError('UPLOAD_FAILED')
 finally: c.close()
def list_files(home=None):
 x=_read_secret(home); token=''; files=[]
 for _ in range(5):
  path=API_ROOT+'/files?pageSize=100'+(('&pageToken='+token) if token else '')
  result=_json_request('GET',path,x['api_key']); page=result.get('files',[])
  if isinstance(page,list):files.extend(v for v in page if isinstance(v,dict))
  token=result.get('nextPageToken')
  if not token:break
  if not re.fullmatch(r'[A-Za-z0-9_-]{1,512}',token):raise GeminiError('INVALID_PAGE_TOKEN')
 return files


def get_file(name,home=None):
 x=_read_secret(home)
 if not isinstance(name,str) or not re.fullmatch(r'files/[A-Za-z0-9_-]{1,128}',name): raise GeminiError('INVALID_REMOTE_FILE')
 return _json_request('GET',API_ROOT+'/'+name,x['api_key'])
def delete_file(name,home=None):
 x=_read_secret(home)
 if not isinstance(name,str) or not re.fullmatch(r'files/[A-Za-z0-9_-]{1,128}',name): raise GeminiError('INVALID_REMOTE_FILE')
 _json_request('DELETE',API_ROOT+'/'+name,x['api_key'])
def generate_content(model,file_uri,prompt,home=None):
 x=_read_secret(home)
 if model not in MODEL_ALLOWLIST or x.get('model')!=model: raise GeminiError('MODEL_NOT_ALLOWED')
 p=urlsplit(file_uri) if isinstance(file_uri,str) else None
 if not p or p.scheme!='https' or p.hostname!=HOST: raise GeminiError('INVALID_REMOTE_FILE')
 body={'contents':[{'role':'user','parts':[{'text':prompt[:24000]},{'file_data':{'mime_type':'video/mp4','file_uri':file_uri}}]}],'generationConfig':{'responseMimeType':'application/json','responseSchema':RESPONSE_SCHEMA}}
 return _json_request('POST',API_ROOT+'/models/'+model+':generateContent',x['api_key'],body)
def validate_analysis(data,duration,candidate_ids=()):
 try:
  if isinstance(data,str): data=json.loads(data)
  if not isinstance(data,dict): return None
  titles,tags,evidence=data['titles'],data['hashtags'],data['evidence']
  if not isinstance(titles,list) or len(titles)!=3 or any(not isinstance(v,str) or not 8<=len(v.strip())<=90 for v in titles) or len({v.casefold() for v in titles})!=3: return None
  if type(data['best_title_index']) is not int or data['best_title_index'] not in range(3): return None
  if not isinstance(tags,list) or len(tags)!=5 or any(not isinstance(v,str) or not re.fullmatch(r'#[\wÀ-ÿ]{2,40}',v) for v in tags) or len({v.casefold() for v in tags})!=5: return None
  for k in ('quality_score','engagement_score'):
   if type(data[k]) is not int or not 0<=data[k]<=100: return None
  s,e=data['start_seconds'],data['end_seconds']
  if (type(s) not in (int,float) or type(e) not in (int,float) or not math.isfinite(s)
      or not math.isfinite(e) or not 0<=s<e<=duration): return None
  if not isinstance(data['caption'],str) or not 1<=len(data['caption'])<=1000 or not isinstance(data['description'],str) or len(data['description'])>500: return None
  for key,limit in (('category',80),('main_subject',180),('summary',700),('continuity_reason',500)):
   if not isinstance(data[key],str) or len(data[key])>limit: return None
  if type(data['cut_incomplete']) is not bool: return None
  ids=data['continuity_candidate_ids']
  if not isinstance(ids,list) or len(ids)>3 or any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',v) for v in ids) or len(set(ids))!=len(ids): return None
  if type(data['continuity_confidence']) not in (int,float) or not math.isfinite(data['continuity_confidence']) or not 0<=data['continuity_confidence']<=1: return None
  if ids and data['continuity_confidence']<0.70: return None
  if not isinstance(evidence,list) or len(evidence)>20: return None
  previous_start=0.0
  for item in evidence:
   if not isinstance(item,dict): return None
   start,end,confidence=item['start_seconds'],item['end_seconds'],item['confidence']
   if (type(start) not in (int,float) or type(end) not in (int,float) or type(confidence) not in (int,float)
       or not math.isfinite(start) or not math.isfinite(end) or not math.isfinite(confidence)
       or not 0<=previous_start<=start<=end<=duration or not isinstance(item['text'],str)
       or len(item['text'])>320 or not 0<=confidence<=1): return None
   previous_start=start
  if (any(v not in candidate_ids for v in data['continuity_candidate_ids'])
      or type(data['cut_incomplete']) is not bool
      or data['speaker_distinction'] not in ('discernible','uncertain')): return None
  return data
 except (KeyError,TypeError,ValueError,json.JSONDecodeError): return None


def usable_for_review(data,duration,score):
 """Gemini is an alternate analysis gate only when both existing and model scores pass."""
 try:
  if type(score) not in (int,float) or not math.isfinite(score) or score<85:return False
  if type(duration) not in (int,float) or not math.isfinite(duration) or duration<=0:return False
  if not isinstance(data,dict) or type(data.get('quality_score')) is not int or data['quality_score']<85:return False
  if data.get('cut_incomplete') is not False:return False
  titles=data.get('titles');best=data.get('best_title_index');tags=data.get('hashtags')
  if (not isinstance(titles,list) or len(titles)!=3 or type(best) is not int or best not in range(3)
      or any(not isinstance(t,str) or not t.strip() for t in titles)
      or not isinstance(data.get('caption'),str) or not data['caption'].strip()
      or not isinstance(tags,list) or len(tags)!=5 or any(not isinstance(t,str) or not t.startswith('#') for t in tags)):
   return False
  start,end=data.get('start_seconds'),data.get('end_seconds')
  if type(start) not in (int,float) or type(end) not in (int,float) or not math.isfinite(start) or not math.isfinite(end) or not 0<=start<end<=duration:return False
  evidence=data.get('evidence')
  if not isinstance(evidence,list):return False
  proof=[x for x in evidence if isinstance(x,dict) and type(x.get('confidence')) in (int,float)
      and math.isfinite(x['confidence']) and x['confidence']>=0.85
      and type(x.get('start_seconds')) in (int,float) and type(x.get('end_seconds')) in (int,float)
      and math.isfinite(x['start_seconds']) and math.isfinite(x['end_seconds'])
      and isinstance(x.get('text'),str) and bool(x['text'].strip())
      and 0<=x['start_seconds']<=x['end_seconds']<=duration
      and start<=x['start_seconds']<=x['end_seconds']<=end]
  if not proof:return False
  span=end-start; edge=max(0.5,span*0.2)
  beginning=[x for x in proof if x['start_seconds']<=start+edge]
  ending=[x for x in proof if x['end_seconds']>=end-edge]
  if not beginning or not ending:return False
  return span<10 or any(a is not b and a['start_seconds']<b['start_seconds'] for a in beginning for b in ending)
 except (TypeError,ValueError):return False
