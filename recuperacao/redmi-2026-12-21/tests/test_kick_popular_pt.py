import unittest
from core.kick_oauth import PopularFeed, TOKEN, CHANNELS, PROFILE
from urllib.parse import parse_qs,urlsplit
def row(slug,lang,count):
    return dict(slug=slug,language=lang,viewer_count=count,profile_picture='https://files.kick.com/images/avatar.png')
class Fixture:
    def __init__(self,rows):self.rows=rows;self.calls=[]
    def __call__(self,url,wire,headers):
        self.calls.append(url)
        if url==TOKEN:return {'access_token':'test-token-only','expires_in':3600}
        if url.startswith(CHANNELS+'?'):return {'data':[{'slug':'manualfavorite','broadcaster_user_id':2,'stream':{'is_live':True}}]}
        if url.startswith(PROFILE+'?'):return {'data':[{'user_id':2,'name':'Manual','profile_picture':None}]}
        return {'data':self.rows}
class PopularPT(unittest.TestCase):
    def test_provider_request_filters_portuguese(self):
        f=Fixture([row('br','pt',12)])
        self.assertEqual(PopularFeed(request=f).get(('client','test'))[0]['slug'],'br')
        self.assertEqual(parse_qs(urlsplit(f.calls[-1]).query).get('language'),['pt'])
    def test_rejects_foreign_missing_and_invalid_languages(self):
        f=Fixture([row('foreign','ja',999),row('unset',None,999),row('spanish','es',999),row('br','pt',100),row('br2','pt-BR',20)])
        self.assertEqual([x['slug'] for x in PopularFeed(request=f).get(('client','test'))],['br','br2'])
    def test_only_foreign_means_empty(self):
        f=Fixture([row('english','en',500),row('unknown','',100)])
        self.assertEqual(PopularFeed(request=f).get(('client','test')),[])
    def test_sort_dedup_limit_and_cache(self):
        f=Fixture([row('br'+str(i),'pt',i+1) for i in range(16)]+[row('br15','pt',999)])
        feed=PopularFeed(request=f,clock=lambda:100)
        results=feed.get(('client','test'))
        self.assertEqual(len(results),12)
        self.assertEqual(results[0]['slug'],'br15')
        self.assertEqual(len({x['slug'] for x in results}),12)
        calls=len(f.calls)
        self.assertEqual(feed.get(('client','test')),results)
        self.assertEqual(len(f.calls),calls)
    def test_favorite_lookup_unrestricted(self):
        f=Fixture([])
        feed=PopularFeed(request=f)
        self.assertEqual(feed.channels(('client','test'),['manualfavorite']),[dict(slug='manualfavorite',live=True,name='Manual',avatar=None)])
if __name__=='__main__':unittest.main()
