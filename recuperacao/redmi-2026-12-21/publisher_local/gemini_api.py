"""Free-tier-only Gemini REST client for the local CortaLive publisher."""
import hashlib, http.client, json, math, os, re, secrets, ssl, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit

HOST='generativelanguage.googleapis.com'; API_ROOT='/v1beta'; UPLOAD_ROOT='/upload/v1beta/files'
MODEL_ALLOWLIST=('gemini-3.5-flash-lite','gemini-3.8-flash','gemini-3.1-flash-lite'); LEGACY_MODEL='gemini-2.5-flash-lite'; DEFAULT_MODEL=MODEL_ALLOWLIST[0]; MAX_RESPONSE=8*1024*1024; CHUNK=256*1024; UPLOAD_BYTES_PER_SECOND=512*1024; TIMEOUT=30
AI_STUDIO_LIMITS='https://aistudio.google.com/rate-limit'; PRIVACY_URL='https://ai.google.dev/gemini-api/terms'
MODEL_CATALOG=({'id':'gemini-3.5-flash-lite','label':'Gemini 3.5 Flash-Lite','tier':'Standard gratuito','default':True},{'id':'gemini-3.8-flash','label':'Gemini 3.8 Flash','tier':'Standard gratuito','default':False},{'id':'gemini-3.1-flash-lite','label':'Gemini 3.1 Flash-Lite','tier':'Standard gratuito','default':False})
QUOTA_FIELDS=('rpm','tpm','rpd')
QUOTA_LIMITS={'rpm':10000,'tpm':100000000,'rpd':1000000}
SAFE_404_REASONS=frozenset({'MODEL_NOT_FOUND','NOT_FOUND','METHOD_NOT_FOUND','API_NOT_ENABLED'})
RESPONSE_SCHEMA={'type':'OBJECT','properties':{
 'titles':{'type':'ARRAY','items':{'type':'STRING'},'minItems':3,'maxItems':3},'best_title_index':{'type':'INTEGER','minimum':0,'maximum':2},
 'caption':{'type':'STRING'},'hashtags':{'type':'ARRAY','items':{'type':'STRING'},'minItems':5,'maxItems':5},'description':{'type':'STRING'},
 'quality_score':{'type':'INTEGER','minimum':0,'maximum':100},'engagement_score':{'type':'INTEGER','minimum':0,'maximum':100},'category':{'type':'STRING'},'main_subject':{'type':'STRING'},'summary':{'type':'STRING'},
 'start_seconds':{'type':'NUMBER','minimum':0},'end_seconds':{'type':'NUMBER','minimum':0},'cut_incomplete':{'type':'BOOLEAN'},'speaker_distinction':{'type':'STRING','enum':['discernible','uncertain']},
 'evidence':{'type':'ARRAY','items':{'type':'OBJECT','properties':{'start_seconds':{'type':'NUMBER','minimum':0},'end_seconds':{'type':'NUMBER','minimum':0},'text':{'type':'STRING'},'confidence':{'type':'NUMBER','minimum':0,'maximum':1}},'required':['start_seconds','end_seconds','text','confidence']}},
 'continuity_candidate_ids':{'type':'ARRAY','items':{'type':'STRING'},'maxItems':3},'continuity_confidence':{'type':'NUMBER','minimum':0,'maximum':1},'continuity_reason':{'type':'STRING'},
 'layout_scenes':{'type':'ARRAY','maxItems':8,'items':{'type':'OBJECT','properties':{
 'start':{'type':'NUMBER'},'end':{'type':'NUMBER'},'mode':{'type':'STRING','enum':['reaction','solo','group','reaction_large','content']},
 'confidence':{'type':'NUMBER','minimum':0,'maximum':1},'reason':{'type':'STRING'},
 'camera':{'type':'ARRAY','items':{'type':'NUMBER','minimum':0,'maximum':1},'maxItems':4},
 'effect':{'type':'STRING','enum':['none','closeup','monochrome','object']},
 'detail':{'type':'ARRAY','items':{'type':'NUMBER','minimum':0,'maximum':1},'maxItems':4}},
 'required':['start','end','mode','confidence','reason','camera']}}},
 'required':['titles','best_title_index','caption','hashtags','description','quality_score','engagement_score','category','main_subject','summary','start_seconds','end_seconds','cut_incomplete','speaker_distinction','evidence','continuity_candidate_ids','continuity_confidence','continuity_reason','layout_scenes']}

class GeminiError(RuntimeError):
 def __init__(self,code='INTEGRATION_UNAVAILABLE',retry_after=None,reason=None): super().__init__(code); self.code=code; self.retry_after=retry_after; self.reason=reason if reason in SAFE_404_REASONS else None

def secret_path(home=None): return Path(home or os.environ.get('CORTALIVE_PUBLISHER_HOME',str(Path.home()/'.cortalive-publisher-local'))) / 'gemini-private.json'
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
def project_ref(api_key):
 return hashlib.sha256(api_key.encode('utf-8')).hexdigest()[:16]

def _empty_quota_profiles():
 return {m:{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'} for m in (*MODEL_ALLOWLIST,LEGACY_MODEL)}

def _normalize_quota_set(raw):
 profiles=_empty_quota_profiles()
 if not isinstance(raw,dict):return profiles
 for model in profiles:
  value=raw.get(model)
  if not isinstance(value,dict):continue
  vals={}
  for name,high in QUOTA_LIMITS.items():
   n=value.get(name)
   vals[name]=n if type(n) is int and 1<=n<=high else None
  source=value.get('source') if value.get('source') in ('ai_studio_confirmed','user_entered','unknown') else ('user_entered' if all(vals.values()) else 'unknown')
  if not all(vals.values()) and source=='ai_studio_confirmed':source='user_entered'
  profiles[model]={**vals,'source':source}
 return profiles

def _all_project_profiles(config):
 key=config.get('api_key')
 ref=project_ref(key) if isinstance(key,str) else ''
 raw=config.get('quota_by_project_model')
 if isinstance(raw,dict):
  profiles={}
  for project,items in raw.items():
   if not re.fullmatch(r'[0-9a-f]{16}',str(project)):continue
   profiles[project]=_normalize_quota_set(items)
  if ref in profiles:return profiles
  return profiles
 # Migrate existing single-project quota settings without changing their model or counts.
 legacy_map=config.get('quota_by_model')
 if isinstance(legacy_map,dict):active=_normalize_quota_set(legacy_map)
 else:
  active=_empty_quota_profiles()
  old=config.get('model',LEGACY_MODEL)
  if old not in active:old=LEGACY_MODEL
  vals={}
  for name,high in QUOTA_LIMITS.items():
   n=config.get(name)
   vals[name]=n if type(n) is int and 1<=n<=high else None
  active[old]={**vals,'source':'user_entered' if all(vals.values()) else 'unknown'}
 profiles={ref:active} if ref else {}
 return profiles

def _quota_profiles(config):
 ref=project_ref(config['api_key']) if isinstance(config.get('api_key'),str) else ''
 return _all_project_profiles(config).get(ref,_empty_quota_profiles())

def _active_quota(config):
 model=config.get('model')
 profile=_quota_profiles(config).get(model,{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'})
 return {**profile,'source':profile['source']}

def _read_secret(home=None):
 p=secret_path(home)
 try:
  if p.parent.is_symlink() or p.is_symlink() or p.stat().st_mode&0o077: raise GeminiError('PRIVATE_CONFIG_PERMISSIONS')
  x=json.loads(p.read_text(encoding='utf-8')); k=x.get('api_key')
  if not isinstance(k,str) or not re.fullmatch(r'(?:AQ\.)?[A-Za-z0-9_-]{20,256}',k): raise GeminiError('KEY_NOT_CONFIGURED')
  x['quota_by_model']=_quota_profiles(x)
  x.update(_active_quota(x))
  return x
 except FileNotFoundError: raise GeminiError('KEY_NOT_CONFIGURED')
 except (OSError,ValueError,TypeError): raise GeminiError('PRIVATE_CONFIG_UNAVAILABLE')
def public_status(home=None):
 try:
  x=_read_secret(home); stored_model=x.get('model'); model=stored_model if stored_model in MODEL_ALLOWLIST else DEFAULT_MODEL
  profiles=x['quota_by_model']; quota=profiles[model]
  configured_model=stored_model if stored_model in (*MODEL_ALLOWLIST,LEGACY_MODEL) else None
  generation_eligible=(stored_model in MODEL_ALLOWLIST and x.get('enabled') is True and x.get('free_project_confirmed') is True and x.get('google_media_consent') is True and quota['source']=='ai_studio_confirmed' and all(quota.get(n) for n in QUOTA_FIELDS))
  return {'configured':True,'enabled':x.get('enabled') is True and stored_model in MODEL_ALLOWLIST,'free_project_confirmed':x.get('free_project_confirmed') is True,'google_media_consent':x.get('google_media_consent') is True,'model':model,'stored_model':configured_model,'project_ref':project_ref(x['api_key']),'legacy_model':LEGACY_MODEL if stored_model==LEGACY_MODEL else None,'models':[dict(m) for m in MODEL_CATALOG],'key_masked':'••••'+x['api_key'][-4:],'quota':{**{n:quota.get(n) for n in QUOTA_FIELDS},'source':quota['source']},'quota_by_model':{k:{**{n:v.get(n) for n in QUOTA_FIELDS},'source':v['source']} for k,v in profiles.items()},'generation_eligible':generation_eligible,'daily_goal':x.get('daily_goal',25),'upload_kib_per_second':x.get('upload_kib_per_second',512),'limits_url':AI_STUDIO_LIMITS,'privacy_url':PRIVACY_URL}
 except GeminiError: return {'configured':False,'enabled':False,'free_project_confirmed':False,'google_media_consent':False,'model':DEFAULT_MODEL,'stored_model':None,'project_ref':None,'legacy_model':None,'models':[dict(m) for m in MODEL_CATALOG],'key_masked':None,'quota':{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'},'quota_by_model':{m:{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'} for m in (*MODEL_ALLOWLIST,LEGACY_MODEL)},'generation_eligible':False,'daily_goal':25,'upload_kib_per_second':512,'limits_url':AI_STUDIO_LIMITS,'privacy_url':PRIVACY_URL}
def save_settings(payload,home=None):
 if not isinstance(payload,dict): raise ValueError('Configuração inválida')
 current={}
 try: current=_read_secret(home)
 except GeminiError as e:
  if e.code!='KEY_NOT_CONFIGURED': raise ValueError('Configuração local indisponível')
 if payload.get('remove_key') is True: secret_path(home).unlink(missing_ok=True); return public_status(home)
 key=payload.get('api_key')
 if isinstance(key,str): key=key.strip()
 if key in (None,''): key=current.get('api_key')
 if not isinstance(key,str) or not re.fullmatch(r'(?:AQ\.)?[A-Za-z0-9_-]{20,256}',key): raise ValueError('Informe uma chave válida no campo protegido')
 enabled=payload.get('enabled') is True; free=payload.get('free_project_confirmed') is True; consent=payload.get('google_media_consent') is True
 if enabled and not (free and consent): raise ValueError('Confirme projeto sem Cloud Billing e envio de mídia ao Google')
 model=payload.get('model',current.get('model',DEFAULT_MODEL))
 if model not in MODEL_ALLOWLIST and not (model==LEGACY_MODEL and not enabled): raise ValueError('Selecione um modelo atual compatível; o perfil 2.5 legado está preservado e desativado')
 profile_sets=_all_project_profiles(current) if current else {}
 ref=project_ref(key);same_project=not current or key==current.get('api_key')
 profiles=profile_sets.get(ref,_empty_quota_profiles())
 old_profile=profiles.get(model,{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'})
 quota={}
 for name,high in QUOTA_LIMITS.items():
  v=payload.get(name,old_profile.get(name)) if same_project else None
  if v in ('',None): v=None
  elif type(v) is not int or not 1<=v<=high: raise ValueError('Limite informado inválido')
  quota[name]=v
 confirmed=same_project and payload.get('quota_confirmed') is True
 source='ai_studio_confirmed' if confirmed and all(quota[n] is not None for n in QUOTA_FIELDS) else ('user_entered' if all(quota[n] is not None for n in QUOTA_FIELDS) else 'unknown')
 profiles[model]={**quota,'source':source}
 profile_sets[ref]=profiles
 if enabled and source!='ai_studio_confirmed': raise ValueError('Para ativar, informe e confirme RPM, TPM e RPD do modelo selecionado no AI Studio para este projeto')
 goal=payload.get('daily_goal',current.get('daily_goal',25))
 if type(goal) is not int or goal not in (25,50,100): raise ValueError('Meta diária inválida')
 speed=payload.get('upload_kib_per_second',current.get('upload_kib_per_second',512))
 if type(speed) is not int or speed not in (512,768,1024,1536,2048): raise ValueError('Banda de upload inválida')
 obj={'api_key':key,'enabled':enabled,'free_project_confirmed':free,'google_media_consent':consent,'model':model,'quota_by_project_model':profile_sets,'rpm':quota['rpm'],'tpm':quota['tpm'],'rpd':quota['rpd'],'quota_source':source,'daily_goal':goal,'upload_kib_per_second':speed}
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
  retry=r.getheader('Retry-After'); code='RATE_LIMITED' if r.status==429 else 'AUTH_OR_PERMISSION' if r.status in (401,403) else 'NOT_FOUND' if r.status==404 else 'REMOTE_ERROR'
  reason=None
  if r.status==404:
   try:
    error=json.loads(r.read(8192).decode('utf-8')).get('error',{})
    raw=error.get('status') if isinstance(error,dict) else None
    message=error.get('message','').casefold() if isinstance(error,dict) and isinstance(error.get('message'),str) else ''
    if raw in SAFE_404_REASONS and raw!='NOT_FOUND':reason=raw
    elif 'model' in message and ('not found' in message or 'not supported' in message):reason='MODEL_NOT_FOUND'
    elif raw=='NOT_FOUND':reason='NOT_FOUND'
    elif 'method' in message and 'not found' in message:reason='METHOD_NOT_FOUND'
    elif 'api' in message and 'not enabled' in message:reason='API_NOT_ENABLED'
    else:reason='NOT_FOUND'
   except (UnicodeError,ValueError,AttributeError,TypeError):reason='NOT_FOUND'
  else:r.read(8192)
  raise GeminiError(code,retry[:40] if retry else None,reason=reason)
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
    raise GeminiError('REMOTE_FILE_NOT_FOUND',reason=e.reason)
   if e.code=='NOT_FOUND' and method=='POST' and ':generateContent' in path:
    raise GeminiError('GENERATION_RESOURCE_NOT_FOUND',reason=e.reason)
   raise
 except (OSError,http.client.HTTPException,ssl.SSLError): raise GeminiError('NETWORK_ERROR')
 finally: c.close()
def list_models(home=None):
 x=_read_secret(home); result=_json_request('GET',API_ROOT+'/models?pageSize=100',x['api_key']); models=[m for m in result.get('models',[]) if isinstance(m,dict)]
 returned={m.get('name','').removeprefix('models/'):set(m.get('supportedGenerationMethods',[])) for m in models}; compatible=[n for n in MODEL_ALLOWLIST if 'generateContent' in returned.get(n,set())]
 return {'models':compatible,'compatible':bool(compatible),'selected_model':x.get('model'),'selected_model_available':x.get('model') in compatible}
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
  if 'layout_scenes' in data:
   from core.dynamic_layout import validate_context
   data=dict(data,layout_scenes=validate_context(data['layout_scenes'],duration))
  return data
 except (KeyError,TypeError,ValueError,json.JSONDecodeError): return None


def usable_for_review(data,duration,score,capture_accepted=False):
 """Gemini is an alternate analysis gate only when capture admission and independent model quality pass."""
 try:
  if type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=100 or (score<85 and capture_accepted is not True):return False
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
