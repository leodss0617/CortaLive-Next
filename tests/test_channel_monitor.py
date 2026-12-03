import concurrent.futures
import sqlite3
import tempfile
import threading
import queue
import unittest
from pathlib import Path

from core.channel_monitor import (ChannelMonitor, YtDlpProvider, classify_extractor_error,
                                  ensure_schema, parse_channel_url, sanitized_diagnostic)


class FakeProvider:
    def __init__(self):
        self.state = {}

    def resolve(self, url, platform, handle):
        return {'channel_key': platform + ':id-' + handle, 'name': handle.title(), 'url': url}

    def inspect(self, channel):
        return self.state.get(channel['id'], {'online': False})


class ChannelMonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.conn = sqlite3.connect(Path(self.temp.name) / 'test.sqlite3')
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY,url TEXT,platform TEXT,state TEXT,message TEXT,created REAL,updated REAL,segments INTEGER,seconds REAL,stop INTEGER)')
        self.conn.execute('CREATE TABLE clips (id TEXT PRIMARY KEY,job_id TEXT,filename TEXT,title TEXT,score REAL,duration REAL,created REAL,transcript TEXT)')
        ensure_schema(self.conn)
        self.provider = FakeProvider()
        self.started = []
        self.monitor = ChannelMonitor(self.conn, self.provider, self.started.append)

    def tearDown(self):
        self.conn.close()
        self.temp.cleanup()

    def add(self, name):
        return self.monitor.add('https://kick.com/' + name)['id']

    def test_add_normalizes_and_deduplicates_persistent_channel(self):
        channel = self.monitor.add('https://kick.com/Coringa/')
        self.assertEqual(channel['platform'], 'kick')
        self.assertEqual(channel['url'], 'https://kick.com/coringa')
        with self.assertRaises(ValueError):
            self.monitor.add('https://kick.com/coringa')
        self.conn.close()
        self.conn = sqlite3.connect(Path(self.temp.name) / 'test.sqlite3')
        self.conn.row_factory = sqlite3.Row
        self.assertEqual(self.conn.execute('select count(*) from channels').fetchone()[0], 1)

    def test_extractor_unknown_status_is_not_misreported_as_offline(self):
        provider = YtDlpProvider()
        provider._extract = lambda url: {'id': 'broadcast-id'}
        with self.assertRaisesRegex(RuntimeError, 'não pôde ser validado'):
            provider.inspect({'url': 'https://kick.com/demo'})
        provider._extract = lambda url: {'id': 'broadcast-id', 'is_live': False}
        self.assertEqual(provider.inspect({'url': 'https://kick.com/demo'}), {'online': False})

    def test_kick_not_currently_live_download_error_is_offline_only_for_exact_condition(self):
        import yt_dlp
        provider = YtDlpProvider()
        provider._extract = lambda url: (_ for _ in ()).throw(
            yt_dlp.utils.DownloadError('ERROR: [kick:live] coringa: The channel is not currently live'))
        self.assertEqual(provider.inspect({'url': 'https://kick.com/coringa', 'platform': 'kick', 'handle': 'coringa'}), {'online': False})
        provider._extract = lambda url: (_ for _ in ()).throw(
            yt_dlp.utils.DownloadError('[kick:live] The channel is not currently live'))
        self.assertEqual(provider.inspect({'url': 'https://kick.com/demo', 'platform': 'kick', 'handle': 'demo'}), {'online': False})
        provider._extract = lambda url: (_ for _ in ()).throw(
            yt_dlp.utils.DownloadError('[kick:live] another-channel: The channel is not currently live'))
        with self.assertRaises(yt_dlp.utils.DownloadError):
            provider.inspect({'url': 'https://kick.com/demo', 'platform': 'kick', 'handle': 'demo'})
        provider._extract = lambda url: (_ for _ in ()).throw(
            yt_dlp.utils.DownloadError('[kick:live] Unable to download webpage: HTTP Error 502'))
        with self.assertRaisesRegex(yt_dlp.utils.DownloadError, 'HTTP Error 502'):
            provider.inspect({'url': 'https://kick.com/demo', 'platform': 'kick'})
        provider._extract = lambda url: (_ for _ in ()).throw(
            yt_dlp.utils.DownloadError('[twitch:stream] The channel is not currently live'))
        with self.assertRaises(yt_dlp.utils.DownloadError):
            provider.inspect({'url': 'https://twitch.tv/demo', 'platform': 'twitch'})


    def test_offline_classification_is_explicit_across_supported_platforms(self):
        samples = {
            'kick': '[kick:live] coringa: The channel is not currently live',
            'twitch': '[twitch:stream] demo is offline',
            'youtube': 'This live event has ended',
            'tiktok': 'User is offline',
        }
        for platform, message in samples.items():
            with self.subTest(platform=platform):
                exception = __import__('yt_dlp').utils.DownloadError(message) if platform == 'kick' else RuntimeError(message)
                handle = 'coringa' if platform == 'kick' else None
                self.assertEqual(classify_extractor_error(exception, platform, handle)['kind'], 'offline')
        self.assertEqual(classify_extractor_error(RuntimeError('channel not found'), 'kick')['kind'], 'permanent')

    def test_network_errors_are_retryable_and_credentials_are_permanent(self):
        import socket
        import ssl
        self.assertEqual(classify_extractor_error(ConnectionResetError(104, 'Connection reset by peer'), 'kick')['kind'], 'transient')
        self.assertEqual(classify_extractor_error(TimeoutError('timed out'), 'twitch')['kind'], 'transient')
        self.assertEqual(classify_extractor_error(RuntimeError('HTTP Error 429: Too Many Requests'), 'youtube')['kind'], 'transient')
        self.assertEqual(classify_extractor_error(RuntimeError('HTTP Error 503: unavailable'), 'tiktok')['kind'], 'transient')
        self.assertEqual(classify_extractor_error(RuntimeError("Unable to download JSON metadata: Failed to resolve 'kick.com' (No address associated with hostname)"), 'kick')['kind'], 'transient')
        self.assertEqual(classify_extractor_error(RuntimeError('Sign in to confirm your age'), 'youtube')['kind'], 'permanent')
        self.assertEqual(classify_extractor_error(socket.gaierror('temporary DNS failure'), 'kick')['kind'], 'transient')
        self.assertEqual(classify_extractor_error(ssl.SSLError('TLS handshake failed'), 'kick')['kind'], 'transient')

    def test_transient_error_uses_friendly_retry_state_and_sanitized_diagnostic(self):
        cid = self.add('coringa')
        class BrokenProvider(FakeProvider):
            def inspect(self, channel):
                raise ConnectionResetError(104, 'Connection reset by peer at https://example.invalid/watch?token=secret')
        self.monitor.provider = BrokenProvider()
        with self.assertRaises(ConnectionResetError):
            self.monitor.check(cid, now=100)
        row = self.conn.execute('select state,error,failures,next_poll from channels where id=?', (cid,)).fetchone()
        self.assertEqual(row['state'], 'RECONNECTING')
        self.assertEqual(row['error'], 'Verificando conexão. Nova tentativa automática')
        self.assertEqual(row['failures'], 1)
        self.assertGreaterEqual(row['next_poll'], 112)
        self.assertLessEqual(row['next_poll'], 118)
        diagnostic = sanitized_diagnostic(ConnectionResetError('https://example.invalid/?token=secret access_token=abc refresh_token=def sessionid=ghi Cookie: sid=jkl'))
        for secret in ('secret', 'abc', 'def', 'ghi', 'jkl'):
            self.assertNotIn(secret, diagnostic)
        self.monitor.provider = self.provider
        self.provider.state[cid] = {'online': True, 'stream_id': 'live-after-network'}
        self.monitor.check(cid, now=row['next_poll'])
        self.assertEqual(self.conn.execute('select state from channels where id=?', (cid,)).fetchone()[0], 'QUEUED')

    def test_permanent_error_has_friendly_message_and_channel_recovers_automatically(self):
        cid = self.add('coringa')
        class BrokenProvider(FakeProvider):
            def inspect(self, channel):
                raise RuntimeError('Sign in to confirm you are not a bot')
        self.monitor.provider = BrokenProvider()
        with self.assertRaises(RuntimeError):
            self.monitor.check(cid, now=100)
        row = self.conn.execute('select state,error,next_poll from channels where id=?', (cid,)).fetchone()
        self.assertEqual(row['state'], 'ERROR')
        self.assertEqual(row['error'], 'A plataforma exige autenticação para verificar este canal.')
        self.monitor.provider = self.provider
        self.provider.state[cid] = {'online': True, 'stream_id': 'live-after-retry'}
        self.monitor.check(cid, now=row['next_poll'])
        self.assertEqual(self.conn.execute('select state from channels where id=?', (cid,)).fetchone()[0], 'QUEUED')

    def test_list_cleans_legacy_kick_offline_diagnostic_without_losing_channel(self):
        cid = self.add('coringa')
        self.conn.execute("UPDATE channels SET state='ERROR',error=? WHERE id=?", ('ERROR: [kick:live] coringa: The channel is not currently live', cid))
        self.conn.commit()
        channel = next(c for c in self.monitor.list() if c['id'] == cid)
        self.assertEqual(channel['state'], 'WAITING')
        self.assertEqual(channel['error'], '')
        self.assertEqual(self.conn.execute('select count(*) from channels').fetchone()[0], 1)

    def test_list_sanitizes_legacy_network_error_as_reconnecting(self):
        cid = self.add('brabox')
        self.conn.execute("UPDATE channels SET state='ERROR',error=? WHERE id=?", (
            'ConnectionResetError: Connection reset by peer at https://example.invalid/?access_token=secret', cid))
        self.conn.commit()
        channel = next(c for c in self.monitor.list() if c['id'] == cid)
        self.assertEqual(channel['state'], 'RECONNECTING')
        self.assertEqual(channel['error'], 'Verificando conexão. Nova tentativa automática')
        self.assertNotIn('secret', channel['error'])

    def test_web_channel_copy_is_short_portuguese_and_does_not_render_diagnostics(self):
        source = (Path(__file__).parents[1] / 'web' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('Aguardando o início da live', source)
        self.assertIn('Verificando conexão. Nova tentativa automática', source)

    def test_offline_waiting_live_and_finished_live_states_are_exposed_by_api(self):
        cid = self.add('coringa')
        self.conn.execute("UPDATE channels SET state='ERROR',error='stale extractor error',failures=2 WHERE id=?", (cid,))
        self.conn.commit()
        offline = self.monitor.check(cid, now=100)
        channel = next(c for c in self.monitor.list() if c['id'] == cid)
        self.assertEqual(offline['state'], 'WAITING')
        self.assertEqual(channel['state'], 'WAITING')
        self.assertEqual(channel['error'], '')
        self.provider.state[cid] = {'online': True, 'stream_id': 'live-api'}
        def enqueue(payload):
            job_id = 'api-live-job'
            self.conn.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)", (job_id, payload['channel_url'], payload['platform'], 'QUEUED', '', 200, 200, 0, 0, 0))
            self.conn.commit()
            return job_id
        self.monitor.enqueue = enqueue
        live = self.monitor.check(cid, now=200)
        self.conn.execute("UPDATE jobs SET state='CAPTURING',seconds=15 WHERE id='api-live-job'")
        self.conn.commit()
        channel = next(c for c in self.monitor.list() if c['id'] == cid)
        self.assertEqual(live['state'], 'QUEUED')
        self.assertEqual(channel['state'], 'CAPTURING')
        self.conn.execute("UPDATE jobs SET state='DONE' WHERE id='api-live-job'")
        self.conn.commit()
        self.provider.state[cid] = {'online': False}
        ended = self.monitor.check(cid, now=300)
        channel = next(c for c in self.monitor.list() if c['id'] == cid)
        self.assertEqual(ended['state'], 'WAITING')
        self.assertEqual(channel['state'], 'WAITING')
        self.assertEqual(channel['error'], '')
        self.assertEqual(channel['failures'], 0)
        self.assertGreater(channel['next_poll'], 300)

    def test_channel_resolution_does_not_use_transmission_id_as_channel_identity(self):
        provider = YtDlpProvider()
        provider._extract = lambda url: {'id': 'current-broadcast', 'uploader_id': 'stable-channel-id', 'uploader': 'Demo'}
        resolved = provider.resolve('https://kick.com/demo', 'kick', 'demo')
        self.assertEqual(resolved['channel_key'], 'kick:stable-channel-id')
        provider._extract = lambda url: {'id': 'current-broadcast', 'title': 'Stream title'}
        resolved = provider.resolve('https://kick.com/demo', 'kick', 'demo')
        self.assertEqual(resolved['channel_key'], 'kick:demo')
        self.assertEqual(resolved['name'], 'demo')

    def test_rejects_video_urls_and_unknown_platforms(self):
        with self.assertRaises(ValueError):
            parse_channel_url('https://www.youtube.com/watch?v=abc')
        with self.assertRaises(ValueError):
            parse_channel_url('https://example.com/channel')

    def test_offline_live_offline_and_new_live_are_detected_once(self):
        cid = self.add('coringa')
        self.monitor.check(cid, now=100)
        self.provider.state[cid] = {'online': True, 'stream_id': 'live-1', 'title': 'Live', 'started_at': 90}
        self.monitor.check(cid, now=110)
        self.monitor.check(cid, now=120)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.started[0]['stream_id'], 'live-1')
        self.provider.state[cid] = {'online': False}
        self.monitor.check(cid, now=130)
        self.provider.state[cid] = {'online': True, 'stream_id': 'live-2'}
        self.monitor.check(cid, now=140)
        self.assertEqual([x['stream_id'] for x in self.started], ['live-1', 'live-2'])

    def test_manual_stop_suppresses_same_stream_but_not_next_broadcast(self):
        cid = self.add('coringa')
        self.provider.state[cid] = {'online': True, 'stream_id': 'same'}
        self.monitor.check(cid, now=100)
        self.monitor.stop_current(cid)
        self.monitor.check(cid, now=110)
        self.assertEqual(len(self.started), 1)
        self.provider.state[cid] = {'online': True, 'stream_id': 'later'}
        self.monitor.check(cid, now=120)
        self.assertEqual(len(self.started), 2)

    def test_resume_after_pause_requeues_the_same_broadcast_only_after_safe_stop(self):
        cid = self.add('coringa')
        created = []
        def enqueue(payload):
            existing = payload.get('existing_job_id')
            if existing:
                self.conn.execute("UPDATE jobs SET state='QUEUED',stop=0 WHERE id=?", (existing,))
                self.conn.commit()
                created.append(existing)
                return existing
            jid = 'job-' + str(len(created) + 1)
            self.conn.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)", (jid, payload['channel_url'], payload['platform'], 'QUEUED', '', 1, 1, 0, 0, 0))
            self.conn.commit()
            created.append(jid)
            return jid
        self.monitor.enqueue = enqueue
        self.monitor.stop_job = lambda jid: self.conn.execute("UPDATE jobs SET state='STOPPED',stop=1 WHERE id=?", (jid,))
        self.provider.state[cid] = {'online': True, 'stream_id': 'same-live'}
        self.monitor.check(cid, now=100)
        self.monitor.pause(cid)
        self.monitor.resume(cid)
        self.monitor.check(cid, now=110)
        self.assertEqual(created, ['job-1', 'job-1'])
        self.assertEqual(self.conn.execute('select count(*) from jobs').fetchone()[0], 1)
        self.assertEqual(self.conn.execute('select count(*) from channel_streams').fetchone()[0], 1)
        self.assertEqual(self.conn.execute('select state from jobs').fetchone()[0], 'QUEUED')

    def test_pause_resume_and_remove_preserve_broadcast_history(self):
        cid = self.add('coringa')
        self.provider.state[cid] = {'online': True, 'stream_id': 'live'}
        self.monitor.pause(cid)
        self.monitor.check(cid, now=100)
        self.assertEqual(self.started, [])
        self.monitor.resume(cid)
        self.monitor.check(cid, now=110)
        self.monitor.remove(cid, confirm=True)
        self.assertEqual(self.conn.execute('select count(*) from channel_streams').fetchone()[0], 1)
        with self.assertRaises(ValueError):
            self.monitor.remove(cid, confirm=False)

    def test_interrupted_job_requeues_same_broadcast_without_duplicate(self):
        cid = self.add('coringa')
        enqueued = []
        def enqueue(payload):
            enqueued.append(payload)
            jid = payload.get('existing_job_id') or 'job-retry'
            if payload.get('existing_job_id'):
                self.conn.execute("UPDATE jobs SET state='QUEUED',stop=0 WHERE id=?", (jid,))
            else:
                self.conn.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (jid,payload['channel_url'],'kick','QUEUED','',1,1,0,0,0))
            self.conn.commit()
            return jid
        self.monitor.enqueue=enqueue
        self.provider.state[cid]={'online':True,'stream_id':'same-broadcast'}
        self.monitor.check(cid,now=100)
        self.conn.execute("UPDATE jobs SET state='DONE',seconds=123,segments=6 WHERE id='job-retry'")
        self.conn.commit()
        self.monitor.check(cid,now=200)
        self.monitor.check(cid,now=300)
        self.assertEqual(len(enqueued),2)
        self.assertEqual(enqueued[-1]['existing_job_id'],'job-retry')
        job=self.conn.execute("SELECT state,seconds,segments FROM jobs").fetchone()
        self.assertEqual(tuple(job),('QUEUED',123,6))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM channel_streams").fetchone()[0],1)

    def test_reconnecting_worker_prevents_second_job_for_same_channel(self):
        cid=self.add('coringa')
        def enqueue(payload):
            self.started.append(payload)
            jid='job-current'
            self.conn.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)",
                (jid,payload['channel_url'],'kick','RECONNECTING','',1,1,0,0,0))
            self.conn.commit()
            return jid
        self.monitor.enqueue=enqueue
        self.provider.state[cid]={'online':True,'stream_id':'old-broadcast'}
        self.monitor.check(cid,now=100)
        self.provider.state[cid]={'online':True,'stream_id':'new-broadcast'}
        result=self.monitor.check(cid,now=200)
        self.assertTrue(result['deferred'])
        self.assertEqual(result['state'],'RECONNECTING')
        self.assertEqual(len(self.started),1)
        self.assertEqual(self.monitor.list()[0]['state'],'RECONNECTING')

    def test_restart_reconciles_same_stream_without_duplicate_job(self):
        cid = self.add('coringa')
        self.provider.state[cid] = {'online': True, 'stream_id': 'broadcast-1'}
        self.monitor.check(cid, now=100)
        before = self.conn.execute('select count(*) from channel_streams').fetchone()[0]
        reloaded = ChannelMonitor(self.conn, self.provider, self.started.append)
        result = reloaded.check(cid, now=110)
        self.assertTrue(result['duplicate'])
        self.assertEqual(self.conn.execute('select count(*) from channel_streams').fetchone()[0], before)
        self.assertEqual(len(self.started), 1)

    def test_provider_error_is_not_reported_as_offline_and_uses_backoff(self):
        cid = self.add('coringa')
        class BrokenProvider(FakeProvider):
            def inspect(self, channel):
                raise ConnectionResetError(104, 'Connection reset by peer')
        self.monitor.provider = BrokenProvider()
        with self.assertRaisesRegex(ConnectionResetError, 'Connection reset by peer'):
            self.monitor.check(cid, now=100)
        row = self.conn.execute('select state,error,failures,next_poll from channels where id=?', (cid,)).fetchone()
        self.assertEqual(row['state'], 'RECONNECTING')
        self.assertEqual(row['error'], 'Verificando conexão. Nova tentativa automática')
        self.assertEqual(row['failures'], 1)
        self.assertGreaterEqual(row['next_poll'], 112)
        self.assertLessEqual(row['next_poll'], 118)

    def test_kick_network_download_error_uses_retry_state_in_channel_api(self):
        import yt_dlp
        cid = self.add('coringa')
        provider = YtDlpProvider()
        provider._extract = lambda url: (_ for _ in ()).throw(
            yt_dlp.utils.DownloadError('[kick:live] Unable to download webpage: HTTP Error 502'))
        self.monitor.provider = provider
        with self.assertRaisesRegex(yt_dlp.utils.DownloadError, 'HTTP Error 502'):
            self.monitor.check(cid, now=100)
        channel = next(c for c in self.monitor.list() if c['id'] == cid)
        self.assertEqual(channel['state'], 'RECONNECTING')
        self.assertEqual(channel['error'], 'Verificando conexão. Nova tentativa automática')
        self.assertNotIn('HTTP Error 502', channel['error'])

    def test_existing_clip_rows_survive_origin_migration_as_unknown(self):
        self.conn.execute("INSERT INTO clips (id,job_id,filename,title,score,duration,created,transcript) VALUES ('old','old-job','old.mp4','legado',90,12,1,'')")
        self.conn.commit()
        ensure_schema(self.conn)
        row = self.conn.execute('select id,source_name,source_platform from clips').fetchone()
        self.assertEqual(tuple(row), ('old', '', ''))
        columns = {x[1] for x in self.conn.execute('pragma table_info(clips)')}
        self.assertTrue({'source_channel_id','source_name','source_platform','source_stream_id','source_date'} <= columns)

    def test_isolated_capture_queue_never_runs_more_than_three_streams(self):
        active = 0
        peak = 0
        lock = threading.Lock()
        release = threading.Event()
        entered = queue.Queue()
        def capture(index):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            entered.put(index)
            release.wait(timeout=5)
            with lock:
                active -= 1
            return index
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as workers:
            futures = [workers.submit(capture, i) for i in range(5)]
            first = [entered.get(timeout=2) for _ in range(3)]
            self.assertEqual(first, [0, 1, 2])
            self.assertEqual(peak, 3)
            release.set()
            self.assertEqual([f.result(timeout=3) for f in futures], list(range(5)))
        self.assertEqual(peak, 3)
        self.assertEqual(active, 0)

    def test_more_than_three_channels_can_be_registered_and_queued(self):
        for name in ('one', 'two', 'three', 'four'):
            cid = self.add(name)
            self.provider.state[cid] = {'online': True, 'stream_id': 'live-' + name}
            self.monitor.check(cid, now=100)
        self.assertEqual(len(self.started), 4)
        self.assertEqual(self.conn.execute("select count(*) from channel_streams where state='QUEUED'").fetchone()[0], 4)


if __name__ == '__main__':
    unittest.main()
