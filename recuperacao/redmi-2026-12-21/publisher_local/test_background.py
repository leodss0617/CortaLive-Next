import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from publisher_local.queue_local import Queue
from publisher_local.zernio_send import init_submissions
from publisher_local.background import process,sync,status_of

class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.q=Queue(root/'queue',root/'source')
        (self.q.source/'clips').mkdir(parents=True)
        self.db=sqlite3.connect(self.q.source/'next.sqlite3')
        self.db.execute('CREATE TABLE clips(id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,source_name TEXT)')
        init_submissions(self.q.db)
        self.now=time.time()+1
        self.settings={'privacy_level':'PUBLIC_TO_EVERYONE','content_preview_confirmed':True,'express_consent_given':True,'allow_comment':False,'allow_duet':False,'allow_stitch':False}
        self.info={'creator':{'canPostMore':True},'privacyLevels':[{'value':'PUBLIC_TO_EVERYONE'}],'postingLimits':{'maxVideoDurationSec':600}}
    def tearDown(self):
        self.q.db.close()
        self.db.close()
        self.tmp.cleanup()
    def add(self,ident='a',state='QUEUED',consent=True):
        (self.q.source/'clips'/(ident+'.mp4')).write_bytes(ident.encode())
        self.db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?)',(ident,ident+'.mp4','title',90,90,self.now,'source'))
        self.db.commit()
        self.q.scan()
        r=self.q.db.execute('SELECT * FROM clips WHERE id=?',(ident,)).fetchone()
        payload={'account':'account','caption':'title','settings':dict(self.settings,express_consent_given=consent)}
        self.q.db.execute('INSERT INTO zernio_submissions(clip_id,digest,state,payload,approved_at) VALUES(?,?,?,?,?)',(ident,r['digest'],state,json.dumps(payload),self.now))
        self.q.db.commit()
    def state(self,ident='a'):
        return self.q.db.execute('SELECT state FROM zernio_submissions WHERE clip_id=?',(ident,)).fetchone()[0]
    @patch('publisher_local.background.upload')
    def test_deleted_source_never_uploaded(self,up):
        self.add()
        self.db.execute('DELETE FROM clips WHERE id=?',('a',))
        self.db.commit()
        process(self.q,'key',self.now)
        self.assertEqual(self.state(),'INVALID')
        up.assert_not_called()
    @patch('publisher_local.background.upload')
    def test_no_consent(self,up):
        self.add(consent=False)
        process(self.q,'key',self.now)
        self.assertEqual(self.state(),'INVALID')
        up.assert_not_called()
    @patch('publisher_local.background.upload')
    def test_paused(self,up):
        self.add()
        (self.q.home/'pause').touch()
        process(self.q,'key',self.now)
        self.assertEqual(self.state(),'QUEUED')
        up.assert_not_called()
    @patch('publisher_local.background.creator',side_effect=ConnectionError)
    @patch('publisher_local.background.upload')
    def test_preflight_network_retry(self,up,cr):
        self.add()
        process(self.q,'key',self.now)
        self.assertEqual(self.state(),'QUEUED')
        up.assert_not_called()
    @patch('publisher_local.background.request')
    @patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4')
    @patch('publisher_local.background.creator')
    def test_uncertain_no_retry(self,cr,up,req):
        cr.return_value=('account',self.info)
        req.side_effect=TimeoutError
        self.add()
        process(self.q,'key',self.now)
        process(self.q,'key',self.now+7200)
        self.assertEqual(self.state(),'HOLD')
        req.assert_called_once()
    @patch('publisher_local.background.request')
    @patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4')
    @patch('publisher_local.background.creator')
    def test_submission_and_interval(self,cr,up,req):
        cr.return_value=('account',self.info)
        req.return_value={'post':{'_id':'remote','status':'publishing'}}
        self.add('a')
        self.add('b')
        process(self.q,'key',self.now)
        process(self.q,'key',self.now+10)
        req.assert_called_once()
        self.assertEqual(self.q.db.execute("SELECT COUNT(*) FROM zernio_submissions WHERE state='SUBMITTED'").fetchone()[0],1)
    @patch('publisher_local.background.request',return_value={'post':{'_id':'remote'}})
    @patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4')
    @patch('publisher_local.background.creator')
    def test_creation_order_before_approval_order(self,cr,up,req):
        cr.return_value=('account',self.info)
        self.add('new')
        self.add('old')
        self.q.db.execute("UPDATE clips SET created=? WHERE id='old'",(self.now-300,))
        self.q.db.execute("UPDATE zernio_submissions SET approved_at=? WHERE clip_id='old'",(self.now+1,))
        self.q.db.commit()
        process(self.q,'key',self.now+2)
        self.assertEqual(self.state('old'),'SUBMITTED')
        self.assertEqual(self.state('new'),'QUEUED')
    @patch('publisher_local.background.creator')
    def test_daily_limit(self,cr):
        self.add('next')
        for i in range(15):
            self.add('sent'+str(i),state='PUBLISHED')
        self.q.db.execute("UPDATE zernio_submissions SET attempted_at=? WHERE state='PUBLISHED'",(self.now-7200,))
        self.q.db.commit()
        process(self.q,'key',self.now)
        self.assertEqual(self.state('next'),'QUEUED')
        cr.assert_not_called()
    @patch('publisher_local.background.request')
    def test_confirm_existing(self,req):
        self.add(state='SUBMITTED')
        self.q.db.execute("UPDATE zernio_submissions SET remote_id='remote'")
        self.q.db.commit()
        req.return_value={'post':{'_id':'remote','status':'published','platforms':[{'platform':'tiktok','status':'published','platformPostUrl':'https://www.tiktok.com/@test/video/123'}]}}
        sync(self.q,'key',self.now)
        self.assertEqual(self.state(),'PUBLISHED')
    def test_draft_not_published(self):
        self.assertEqual(status_of({'_id':'remote','status':'published','platforms':[{'platform':'tiktok','status':'published','platformSpecificData':{'isDraft':True}}]},'remote')[0],'DRAFT')
    @patch('publisher_local.background.request')
    @patch('publisher_local.background.upload',return_value='https://media.zernio.com/a.mp4')
    @patch('publisher_local.background.creator')
    def test_draft_and_direct_use_distinct_settings(self,cr,up,req):
        cr.return_value=('account',self.info)
        req.return_value={'post':{'_id':'remote','status':'publishing'}}
        self.settings['draft']=True
        self.add('a')
        self.settings.pop('draft')
        self.add('b')
        self.q.db.execute("UPDATE clips SET created=? WHERE id='a'",(self.now-1,))
        self.q.db.commit()
        process(self.q,'key',self.now)
        self.assertIs(req.call_args.args[2]['tiktokSettings']['draft'],True)
        process(self.q,'key',self.now+3601)
        self.assertNotIn('draft',req.call_args.args[2]['tiktokSettings'])
    def test_expected_draft_without_confirmation_is_not_published(self):
        post={'_id':'remote','status':'published','platforms':[{'platform':'tiktok','status':'published'}]}
        self.assertEqual(status_of(post,'remote',True),('HOLD',None))
        post['platforms'][0]['platformSpecificData']={'isDraft':True}
        self.assertEqual(status_of(post,'remote',True),('DRAFT',None))
        post['platforms'][0]['platformPostUrl']='https://www.tiktok.com/@test/video/123'
        self.assertEqual(status_of(post,'remote',True),('PUBLISHED','https://www.tiktok.com/@test/video/123'))
        post['platforms'][0].pop('platformPostUrl')
        post['status']='publishing'
        self.assertEqual(status_of(post,'remote',True),('SUBMITTED',None))
        post['status']='failed'
        self.assertEqual(status_of(post,'remote',True),('FAILED',None))
    @patch('publisher_local.background.request')
    def test_draft_delivery_later_becomes_public(self,req):
        self.settings['draft']=True
        self.add(state='DRAFT')
        self.q.db.execute("UPDATE zernio_submissions SET remote_id='remote'")
        self.q.db.commit()
        req.return_value={'post':{'_id':'remote','status':'published','platforms':[{'platform':'tiktok','status':'published','platformSpecificData':{'isDraft':True},'platformPostUrl':'https://www.tiktok.com/@test/video/123'}]}}
        sync(self.q,'key',self.now)
        self.assertEqual(self.state(),'PUBLISHED')
    def test_mismatch(self):
        with self.assertRaises(ValueError):status_of({'_id':'other'},'remote')

if __name__=='__main__':unittest.main()
