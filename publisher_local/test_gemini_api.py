import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from publisher_local import gemini_api as g

class FakeResponse:
    def __init__(self, status=200, body=b'{"models":[]}', headers=None):
        self.status=status; self.body=body; self.headers=headers or {}
    def getheader(self, name): return self.headers.get(name)
    def read(self, size=-1): return self.body[:size] if size >= 0 else self.body

class FakeConnection:
    def __init__(self, response): self.response=response; self.calls=[]; self.closed=False
    def request(self,*a,**kw): self.calls.append((a,kw))
    def getresponse(self): return self.response
    def close(self): self.closed=True

class FakeUploadConnection(FakeConnection):
    def __init__(self,response): super().__init__(response); self.sent=bytearray(); self.headers=[]
    def putrequest(self,*args): self.calls.append(('putrequest',args))
    def putheader(self,*args): self.headers.append(args)
    def endheaders(self): pass
    def send(self,data): self.sent.extend(data)

class GeminiApiTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.home=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def config(self, **extra):
        payload={'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','enabled':False,'free_project_confirmed':False,'google_media_consent':False,**extra}
        return g.save_settings(payload,self.home)
    def test_new_config_is_disabled_private_and_never_returns_key(self):
        status=self.config()
        p=g.secret_path(self.home)
        self.assertEqual(p.stat().st_mode & 0o777,0o600)
        self.assertEqual(p.parent.stat().st_mode & 0o777,0o700)
        self.assertNotIn('api_key',status)
        self.assertNotIn('TEST_KEY',json.dumps(status))
        self.assertFalse(status['enabled'])
    def test_new_config_defaults_to_documented_current_model(self):
        status=self.config()
        self.assertEqual(status['model'],'gemini-3.5-flash-lite')
        self.assertEqual(status['models'][0]['id'],'gemini-3.5-flash-lite')
        self.assertEqual(status['models'][1]['id'],'gemini-3.8-flash')

    def test_legacy_quota_stays_with_legacy_model_when_switching(self):
        self.config(model='gemini-2.5-flash-lite',rpm=5,tpm=250000,rpd=20)
        status=g.save_settings({'api_key':'','model':'gemini-3.5-flash-lite','enabled':False,
          'free_project_confirmed':True,'google_media_consent':True,'rpm':None,'tpm':None,'rpd':None},self.home)
        self.assertEqual(status['quota'],{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'})
        stored=g._read_secret(self.home)['quota_by_model']
        self.assertEqual(stored['gemini-2.5-flash-lite'],{'rpm':5,'tpm':250000,'rpd':20,'source':'user_entered'})
        self.assertEqual(stored['gemini-3.5-flash-lite'],{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'})

    def test_legacy_flat_quota_migrates_only_to_legacy_model_profile(self):
        p=g.secret_path(self.home);p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        p.write_text(json.dumps({'api_key':'TEST_KEY_NOT_REAL_012345678901234567890','enabled':True,
          'free_project_confirmed':True,'google_media_consent':True,'model':'gemini-2.5-flash-lite',
          'rpm':5,'tpm':250000,'rpd':20}),encoding='utf-8');p.chmod(0o600)
        status=g.save_settings({'api_key':'','model':'gemini-3.5-flash-lite','enabled':False,
          'free_project_confirmed':True,'google_media_consent':True,'rpm':None,'tpm':None,'rpd':None},self.home)
        self.assertEqual(status['model'],'gemini-3.5-flash-lite')
        self.assertEqual(status['quota']['source'],'unknown')
        profiles=g._read_secret(self.home)['quota_by_model']
        self.assertEqual(profiles['gemini-2.5-flash-lite'],{'rpm':5,'tpm':250000,'rpd':20,'source':'user_entered'})
        self.assertEqual(profiles['gemini-3.5-flash-lite'],{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'})

    def test_project_key_change_does_not_copy_model_quotas(self):
        self.config(model='gemini-3.5-flash-lite',rpm=5,tpm=250000,rpd=20,quota_confirmed=True)
        status=g.save_settings({'api_key':'OTHER_TEST_KEY_NOT_REAL_012345678901234567890','model':'gemini-3.5-flash-lite',
          'enabled':False,'free_project_confirmed':True,'google_media_consent':True,
          'rpm':5,'tpm':250000,'rpd':20,'quota_confirmed':True},self.home)
        self.assertNotEqual(status['project_ref'],None)
        self.assertEqual(status['quota'],{'rpm':None,'tpm':None,'rpd':None,'source':'unknown'})
        saved=g._read_secret(self.home)
        self.assertEqual(saved['quota_by_model']['gemini-3.5-flash-lite']['source'],'unknown')
        self.assertEqual(len(saved['quota_by_project_model']),2)

    def test_generation_404_exposes_only_sanitized_reason(self):
        body=json.dumps({'error':{'code':404,'status':'NOT_FOUND',
          'message':'models/gemini-3.5-flash-lite not found; key=SECRET uri=https://private/video.mp4'}}).encode()
        with self.assertRaises(g.GeminiError) as caught:g._response(FakeConnection(FakeResponse(404,body)))
        self.assertEqual(caught.exception.code,'NOT_FOUND')
        self.assertEqual(caught.exception.reason,'MODEL_NOT_FOUND')
        self.assertNotIn('SECRET',str(caught.exception))
        self.assertNotIn('private/video.mp4',str(caught.exception))
    def test_modern_auth_key_round_trip_and_header(self):
        key='AQ.'+'a'*50
        status=self.config(api_key=' '+key+' ')
        self.assertTrue(status['configured'])
        self.assertNotIn(key,json.dumps(status))
        self.assertEqual(g._read_secret(self.home)['api_key'],key)
        conn=FakeConnection(FakeResponse())
        with patch.object(g,'_connection',return_value=conn):g.list_models(self.home)
        self.assertEqual(conn.calls[0][1]['headers']['x-goog-api-key'],key)

    def test_key_rejects_embedded_whitespace_and_header_injection(self):
        for key in ('AQ.'+'a'*24+'\r\nX-Test: x','AQ.'+'a'*24+' b','AQ.'+'a'*24+'.extra'):
            with self.subTest(key=key),self.assertRaises(ValueError):self.config(api_key=key)

    def test_blank_password_field_reuses_stored_key_without_returning_it(self):
        self.config()
        status=g.save_settings({'api_key':'','enabled':True,'free_project_confirmed':True,'google_media_consent':True,'rpm':5,'tpm':10000,'rpd':50,'quota_confirmed':True},self.home)
        self.assertTrue(status['enabled']); self.assertNotIn('api_key',status)
        self.assertEqual(g._read_secret(self.home)['api_key'],'TEST_KEY_NOT_REAL_012345678901234567890')
    def test_enable_requires_both_free_project_and_media_consent(self):
        with self.assertRaises(ValueError): self.config(enabled=True,free_project_confirmed=True)
        status=self.config(enabled=True,free_project_confirmed=True,google_media_consent=True,rpm=5,tpm=10000,rpd=50,quota_confirmed=True)
        self.assertTrue(status['enabled'])
    def test_unverified_model_rejected_and_remove_deletes_secret(self):
        with self.assertRaises(ValueError): self.config(model='some-paid-model')
        self.config(); g.instance_id(self.home); status=g.save_settings({'remove_key':True},self.home)
        self.assertFalse(status['configured']); self.assertFalse(g.secret_path(self.home).exists()); self.assertTrue((self.home/'gemini-instance-id').is_file())
    def test_models_intersect_allowlist_and_generation_method(self):
        self.config()
        body=json.dumps({'models':[
          {'name':'models/gemini-2.5-flash-lite','supportedGenerationMethods':['generateContent']},
          {'name':'models/gemini-3.5-flash-lite','supportedGenerationMethods':['generateContent']},
          {'name':'models/gemini-3.8-flash','supportedGenerationMethods':['generateContent']},
          {'name':'models/not-allowed','supportedGenerationMethods':['generateContent']},
          {'name':'models/gemini-2.5-pro','supportedGenerationMethods':['embedContent']}]}).encode()
        conn=FakeConnection(FakeResponse(body=body))
        with patch.object(g,'_connection',return_value=conn): result=g.list_models(self.home)
        self.assertEqual(result,{'models':['gemini-3.5-flash-lite','gemini-3.8-flash'],'compatible':True,'selected_model':'gemini-3.5-flash-lite','selected_model_available':True})
        args,kw=conn.calls[0]; self.assertEqual(args[1],'/v1beta/models?pageSize=100')
        self.assertEqual(kw['headers']['x-goog-api-key'],'TEST_KEY_NOT_REAL_012345678901234567890')
        self.assertNotIn('TEST_KEY',args[1])
    def test_delete_missing_remote_file_is_an_idempotent_not_found_signal(self):
        self.config()
        conn=FakeConnection(FakeResponse(404,b'{}'))
        with patch.object(g,'_connection',return_value=conn):
            with self.assertRaises(g.GeminiError) as caught:g.delete_file('files/gone',self.home)
        self.assertEqual(caught.exception.code,'REMOTE_FILE_NOT_FOUND')

    def test_31_flash_lite_has_own_quota_and_video_endpoint(self):
        self.config(model='gemini-3.5-flash-lite',rpm=5,tpm=200000,rpd=20,quota_confirmed=True)
        status=self.config(model='gemini-3.1-flash-lite',enabled=True,free_project_confirmed=True,
          google_media_consent=True,rpm=15,tpm=250000,rpd=500,quota_confirmed=True)
        self.assertTrue(status['generation_eligible'])
        self.assertEqual(status['quota']['rpd'],500)
        self.assertEqual(status['quota_by_model']['gemini-3.5-flash-lite']['rpd'],20)
        body=json.dumps({'candidates':[{'content':{'parts':[{'text':'{}'}]}}]}).encode()
        conn=FakeConnection(FakeResponse(body=body))
        with patch.object(g,'_connection',return_value=conn):
            g.generate_content('gemini-3.1-flash-lite','https://generativelanguage.googleapis.com/files/synthetic','Describe the test video.',self.home)
        args,kw=conn.calls[0]
        self.assertEqual(args[:2],('POST','/v1beta/models/gemini-3.1-flash-lite:generateContent'))
        self.assertEqual(json.loads(kw['body'])['generationConfig']['responseMimeType'],'application/json')

    def test_generate_content_uses_selected_modern_model_and_file_api_schema(self):
        self.config(model='gemini-3.5-flash-lite')
        body=json.dumps({'candidates':[{'content':{'parts':[{'text':'{}'}]}}],
          'usageMetadata':{'promptTokenCount':17,'candidatesTokenCount':8}}).encode()
        conn=FakeConnection(FakeResponse(body=body))
        with patch.object(g,'_connection',return_value=conn):
            result=g.generate_content('gemini-3.5-flash-lite','https://generativelanguage.googleapis.com/files/synthetic',
              'Describe the synthetic test video.',self.home)
        args,kw=conn.calls[0]
        self.assertEqual(args[:2],('POST','/v1beta/models/gemini-3.5-flash-lite:generateContent'))
        sent=json.loads(kw['body'])
        self.assertEqual(sent['contents'][0]['parts'][1]['file_data']['mime_type'],'video/mp4')
        self.assertEqual(sent['generationConfig']['responseMimeType'],'application/json')
        self.assertEqual(result['usageMetadata']['promptTokenCount'],17)

    def test_generation_404_is_classified_without_echoing_provider_body(self):
        self.config(model='gemini-3.5-flash-lite')
        body=json.dumps({'error':{'code':404,'status':'NOT_FOUND','message':
          'models/gemini-3.5-flash-lite not found key=DO_NOT_ECHO file=https://private/video.mp4'}}).encode()
        conn=FakeConnection(FakeResponse(404,body))
        with patch.object(g,'_connection',return_value=conn):
            with self.assertRaises(g.GeminiError) as caught:g.generate_content('gemini-3.5-flash-lite',
              'https://generativelanguage.googleapis.com/files/synthetic','tiny request',self.home)
        self.assertEqual(caught.exception.code,'GENERATION_RESOURCE_NOT_FOUND')
        self.assertEqual(caught.exception.reason,'MODEL_NOT_FOUND')
        self.assertNotIn('DO_NOT_ECHO',str(caught.exception))
        self.assertNotIn('private/video.mp4',str(caught.exception))

    def test_upload_session_url_rejects_other_host_and_credentials(self):
        for url in ('https://evil.example/upload/a','https://key@generativelanguage.googleapis.com/upload/a','http://generativelanguage.googleapis.com/upload/a','https://generativelanguage.googleapis.com.evil/upload/a'):
            with self.assertRaises(g.GeminiError): g._session_path(url)
        self.assertEqual(g._session_path('https://generativelanguage.googleapis.com/upload/v1beta/files?x=abc'),'/upload/v1beta/files?x=abc')
    def test_video_upload_streams_chunks_and_validates_official_session_host(self):
        self.config()
        video=self.home/'sample.mp4'; video.write_bytes(b'0123456789abcdef0123456789')
        start=FakeConnection(FakeResponse(200,b'',{'X-Goog-Upload-URL':'https://generativelanguage.googleapis.com/upload/v1beta/files?upload_id=session'}))
        upload=FakeUploadConnection(FakeResponse(200,b'{"file":{"name":"files/x"}}'))
        with patch.object(g,'CHUNK',7),patch.object(g,'_connection',side_effect=[start,upload]):
            result=g.upload_video(video,self.home,'cortalive-'+'a'*32+'-clip-digest')
        self.assertEqual(result['file']['name'],'files/x')
        self.assertEqual(upload.sent,video.read_bytes())
        self.assertNotIn(('x-goog-api-key','TEST_KEY_NOT_REAL_012345678901234567890'),upload.headers)
        self.assertTrue(any(a=='X-Goog-Upload-Command' and b=='upload, finalize' for a,b in upload.headers))
    def test_upload_rejects_untrusted_session_before_sending_bytes(self):
        self.config(); video=self.home/'sample.mp4'; video.write_bytes(b'video')
        start=FakeConnection(FakeResponse(200,b'',{'X-Goog-Upload-URL':'https://evil.example/upload/v1beta/files?token=x'}))
        with patch.object(g,'_connection',return_value=start):
            with self.assertRaises(g.GeminiError):g.upload_video(video,self.home,'cortalive-'+'a'*32+'-clip-digest')
    def test_http_error_redacts_body_and_carries_retry_after(self):
        conn=FakeConnection(FakeResponse(429,b'{"error":"do not log this"}',{'Retry-After':'37'}))
        with self.assertRaises(g.GeminiError) as caught: g._response(conn)
        self.assertEqual(caught.exception.code,'RATE_LIMITED'); self.assertEqual(caught.exception.retry_after,'37')
        self.assertNotIn('do not log',str(caught.exception))
    def test_structured_result_validates_ranges_and_candidates(self):
        value={'titles':['Primeiro título bom','Segundo título bom','Terceiro título'], 'best_title_index':1,
          'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'description':'Resumo curto',
          'quality_score':88,'engagement_score':76,'category':'jogos','main_subject':'uma corrida','summary':'A pessoa reage a uma corrida.',
          'start_seconds':4,'end_seconds':54,'cut_incomplete':False,'speaker_distinction':'uncertain',
          'evidence':[{'start_seconds':9,'end_seconds':12,'text':'A corrida começa','confidence':0.9}],
          'continuity_candidate_ids':['candidate-a'],'continuity_confidence':0.8,'continuity_reason':'Tema semelhante'}
        self.assertEqual(g.validate_analysis(value,90,['candidate-a']),value)
        self.assertIsNone(g.validate_analysis(value,50,['candidate-a']))
        self.assertIsNone(g.validate_analysis(value,90,[]))


    def test_review_gate_requires_original_and_model_quality_scores(self):
        value={'quality_score':85,'start_seconds':1,'end_seconds':10,'titles':['Primeiro título bom','Segundo título bom','Terceiro título bom'],'best_title_index':0,'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'cut_incomplete':False,'evidence':[{'start_seconds':1,'end_seconds':2,'text':'início','confidence':0.9},{'start_seconds':9,'end_seconds':10,'text':'fim','confidence':0.9}]}
        self.assertTrue(g.usable_for_review(value,90,85))
        self.assertFalse(g.usable_for_review(value,90,84))
        value['quality_score']=84
        self.assertFalse(g.usable_for_review(value,90,100))

    def test_review_gate_rejects_incomplete_cut_and_weak_or_malformed_evidence(self):
        value={'quality_score':90,'start_seconds':1,'end_seconds':10,'cut_incomplete':False,
          'titles':['Primeiro título bom','Segundo título bom','Terceiro título bom'],'best_title_index':0,
          'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],
          'evidence':[{'start_seconds':1,'end_seconds':2,'text':'início','confidence':0.9},{'start_seconds':9,'end_seconds':10,'text':'fim','confidence':0.9}]}
        self.assertTrue(g.usable_for_review(value,90,85))
        value['cut_incomplete']=True
        self.assertFalse(g.usable_for_review(value,90,85))
        value['cut_incomplete']=False
        value['evidence']=[{'start_seconds':4,'end_seconds':6,'text':'somente meio','confidence':0.95}]
        self.assertFalse(g.usable_for_review(value,90,85))
        value['evidence']=[{'start_seconds':1,'end_seconds':2,'text':'evidência','confidence':0.4}]
        self.assertFalse(g.usable_for_review(value,90,85))
        value['evidence']=[{'start_seconds':1,'end_seconds':2,'text':'evidência','confidence':0.9}]
        value['end_seconds']=float('nan')
        self.assertFalse(g.usable_for_review(value,90,85))

    def test_structured_result_requires_list_titles_and_boolean_cut_flag(self):
        value={'titles':['Primeiro título bom','Segundo título bom','Terceiro título'], 'best_title_index':1,
          'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'description':'Resumo curto',
          'quality_score':88,'engagement_score':76,'category':'jogos','main_subject':'uma corrida','summary':'A pessoa reage a uma corrida.',
          'start_seconds':4,'end_seconds':54,'cut_incomplete':False,'speaker_distinction':'uncertain',
          'evidence':[{'start_seconds':9,'end_seconds':12,'text':'A corrida começa','confidence':0.9}],
          'continuity_candidate_ids':[],'continuity_confidence':0.0,'continuity_reason':'Sem candidatos'}
        self.assertIsNotNone(g.validate_analysis(value,90,[]))
        value['titles']='abc'
        self.assertIsNone(g.validate_analysis(value,90,[]))
        value['titles']=['Primeiro título bom','Segundo título bom','Terceiro título']
        value['cut_incomplete']=1
        self.assertIsNone(g.validate_analysis(value,90,[]))

    def test_candidate_ids_and_evidence_order_are_strict(self):
        value={'titles':['Primeiro título bom','Segundo título bom','Terceiro título'], 'best_title_index':1,
          'caption':'Legenda factual','hashtags':['#Games','#Live','#Clipes','#Reacao','#Momento'],'description':'Resumo curto',
          'quality_score':88,'engagement_score':76,'category':'jogos','main_subject':'uma corrida','summary':'A pessoa reage a uma corrida.',
          'start_seconds':4,'end_seconds':54,'cut_incomplete':False,'speaker_distinction':'uncertain',
          'evidence':[{'start_seconds':9,'end_seconds':12,'text':'A corrida começa','confidence':0.9}],
          'continuity_candidate_ids':['candidate-a'],'continuity_confidence':0.9,'continuity_reason':'Continua a corrida.'}
        self.assertIsNotNone(g.validate_analysis(value,90,['candidate-a']))
        self.assertIsNone(g.validate_analysis(value,90,['other']))
        value['continuity_candidate_ids']=['../unsafe']
        self.assertIsNone(g.validate_analysis(value,90,['../unsafe']))
        value['continuity_candidate_ids']=[]
        value['evidence']=[{'start_seconds':20,'end_seconds':22,'text':'fim','confidence':0.9},
                           {'start_seconds':2,'end_seconds':4,'text':'início','confidence':0.9}]
        self.assertIsNone(g.validate_analysis(value,90,[]))

if __name__=='__main__': unittest.main()
