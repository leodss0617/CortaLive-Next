"""Persistent, conservative channel polling and broadcast deduplication."""
from __future__ import annotations

import re
import random
import socket
import sqlite3
import ssl
import time
import uuid
from urllib.parse import urlsplit

ACTIVE_JOBS = ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING','PAUSING')

PLATFORMS = {'kick.com': 'kick', 'twitch.tv': 'twitch', 'youtube.com': 'youtube',
             'youtu.be': 'youtube', 'tiktok.com': 'tiktok'}


def classify_extractor_error(exc, platform, handle=None):
    """Classify verified offline, retryable network, known permanent, and unknown failures."""
    message = str(getattr(exc, 'msg', '') or exc).strip()
    lowered = message.casefold()
    if platform == 'kick' and YtDlpProvider._is_kick_offline_error(exc, platform, handle):
        return {'kind': 'offline', 'message': ''}
    if platform == 'twitch' and re.search(r'\b(?:is|currently) offline\b', lowered):
        return {'kind': 'offline', 'message': ''}
    if platform == 'youtube' and re.search(r'\b(?:live event|live stream|broadcast) (?:has ended|is over|has finished)\b', lowered):
        return {'kind': 'offline', 'message': ''}
    if platform == 'tiktok' and re.search(r'\b(?:user|live|stream) is offline\b', lowered):
        return {'kind': 'offline', 'message': ''}
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError, OSError, ssl.SSLError)):
        return {'kind': 'transient', 'message': 'Verificando conexão. Nova tentativa automática'}
    status = getattr(exc, 'code', None)
    if isinstance(status, int) and (status == 429 or 500 <= status <= 599):
        return {'kind': 'transient', 'message': 'Verificando conexão. Nova tentativa automática'}
    if re.search(r'\b(?:http error\s*)?(?:429|5\d\d)\b|connection reset|connection refused|connection timed out|timed out|timeout|temporary failure|temporarily unavailable|tls|ssl error|network is unreachable|name or service not known|failed to resolve|getaddrinfo failed|no address associated with hostname|name resolution', lowered):
        return {'kind': 'transient', 'message': 'Verificando conexão. Nova tentativa automática'}
    if re.search(r'unsupported url|invalid url|unable to handle url', lowered):
        return {'kind': 'permanent', 'message': 'Endereço de canal inválido. Edite a URL do monitoramento.'}
    if re.search(r'channel (?:does not exist|not found)|user not found|account not found|http error 404', lowered):
        return {'kind': 'permanent', 'message': 'Canal não encontrado. Confira o endereço do canal.'}
    if re.search(r'login required|sign in|authentication required|authorization required|please log in|requires authentication|http error (?:401|403)', lowered):
        return {'kind': 'permanent', 'message': 'A plataforma exige autenticação para verificar este canal.'}
    return {'kind': 'unknown', 'message': 'Não foi possível verificar este canal. Confira o endereço e tente novamente.'}


def sanitized_diagnostic(exc):
    """Return bounded local diagnostics with URLs and credential-like values removed."""
    value = str(getattr(exc, 'msg', '') or exc)
    value = re.sub(r'(?i)\b(?:https?|ftps?|wss?|rtsp)://[^\s\])}>]+', '[url removida]', value)
    value = re.sub(r'(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]+=*', r'\1[redigido]', value)
    value = re.sub(r'(?i)\b(cookie|set-cookie)\s*[:=]\s*[^\r\n]+', r'\1=[redigido]', value)
    secret_key = r'(?:access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|csrf[_-]?token|token|api[_-]?key|client[_-]?secret|key|secret|password|passwd|authorization|session[_-]?id|sessionid)'
    value = re.sub(rf'(?i)\b{secret_key}\s*[:=]\s*([^\s,;&]+)', r'[credencial removida]', value)
    return f'{type(exc).__name__}: {value[:200]}'


def parse_channel_url(value):
    if not isinstance(value, str) or len(value) > 2000:
        raise ValueError('Endereço de canal inválido')
    try:
        p = urlsplit(value.strip())
        host = (p.hostname or '').lower()
        platform = next((v for h, v in PLATFORMS.items() if host == h or host.endswith('.' + h)), None)
        if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443) or not platform:
            raise ValueError
        parts = [x for x in p.path.split('/') if x]
        if platform == 'youtube':
            if host == 'youtu.be' or (parts and parts[0] in ('watch', 'shorts', 'live', 'playlist', 'embed')):
                raise ValueError
            if parts and parts[0] in ('channel', 'c', 'user') and len(parts) > 1:
                handle = parts[1]
            elif parts and (parts[0].startswith('@') or len(parts) == 1):
                handle = parts[0]
            else:
                raise ValueError
        elif platform == 'tiktok':
            if len(parts) != 1 or not parts[0].startswith('@'):
                raise ValueError
            handle = parts[0]
        else:
            if len(parts) != 1 or parts[0].lower() in ('video', 'directory', 'categories', 'discover'):
                raise ValueError
            handle = parts[0]
        if not re.fullmatch(r'[@A-Za-z0-9_.-]{2,100}', handle):
            raise ValueError
        handle = handle.lower() if platform in ('kick', 'twitch') else handle
        if platform == 'youtube':
            base = 'https://www.youtube.com/' + (handle if handle.startswith('@') else 'channel/' + handle if handle.startswith('UC') else handle)
            keypart = handle
        elif platform == 'tiktok':
            base, keypart = 'https://www.tiktok.com/' + handle, handle.lower()
        else:
            base, keypart = f'https://{platform}.com/{handle}', handle
        return {'platform': platform, 'handle': keypart, 'url': base.rstrip('/')}
    except (ValueError, TypeError):
        raise ValueError('Cole o endereço HTTPS de um canal, não de um vídeo ou live') from None


def ensure_schema(conn):
    """Add only new tables/columns. Safe to call on every engine boot."""
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS channels (
      id TEXT PRIMARY KEY, platform TEXT NOT NULL, channel_key TEXT NOT NULL,
      handle TEXT NOT NULL, url TEXT NOT NULL, display_name TEXT NOT NULL,
      enabled INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'WAITING',
      poll_interval INTEGER NOT NULL DEFAULT 180, last_checked REAL NOT NULL DEFAULT 0,
      last_live_at REAL NOT NULL DEFAULT 0, next_poll REAL NOT NULL DEFAULT 0,
      error TEXT NOT NULL DEFAULT '', failures INTEGER NOT NULL DEFAULT 0,
      created REAL NOT NULL, updated REAL NOT NULL,
      UNIQUE(platform, channel_key));
    CREATE INDEX IF NOT EXISTS channels_due_idx ON channels(enabled,next_poll);
    CREATE TABLE IF NOT EXISTS channel_streams (
      id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, channel_key TEXT NOT NULL,
      channel_name TEXT NOT NULL, platform TEXT NOT NULL, channel_url TEXT NOT NULL,
      stream_id TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', started_at REAL NOT NULL DEFAULT 0,
      detected_at REAL NOT NULL, state TEXT NOT NULL DEFAULT 'QUEUED', job_id TEXT NOT NULL DEFAULT '',
      manual_stop INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', updated REAL NOT NULL,
      UNIQUE(channel_id,stream_id));
    CREATE INDEX IF NOT EXISTS channel_stream_job_idx ON channel_streams(job_id);
    ''')
    channel_columns={r[1] for r in conn.execute('PRAGMA table_info(channels)')}
    if 'min_score' not in channel_columns:conn.execute('ALTER TABLE channels ADD COLUMN min_score INTEGER NOT NULL DEFAULT 86')
    clip_columns = {r[1] for r in conn.execute('PRAGMA table_info(clips)')}
    for name, declaration in (
        ('source_channel_id', "TEXT NOT NULL DEFAULT ''"),
        ('source_name', "TEXT NOT NULL DEFAULT ''"),
        ('source_platform', "TEXT NOT NULL DEFAULT ''"),
        ('source_stream_id', "TEXT NOT NULL DEFAULT ''"),
        ('source_date', 'REAL NOT NULL DEFAULT 0'),
    ):
        if name not in clip_columns:
            conn.execute(f'ALTER TABLE clips ADD COLUMN {name} {declaration}')
    conn.commit()


class YtDlpProvider:
    """Best-effort extractor polling. Platform APIs still require real auth validation."""
    @staticmethod
    def _is_kick_offline_error(exc, platform, handle=None):
        """Recognize only Kick's explicit offline DownloadError, never generic failures."""
        if platform != 'kick':
            return False
        try:
            import yt_dlp
        except ImportError:
            return False
        if not isinstance(exc, yt_dlp.utils.DownloadError):
            return False
        message = str(getattr(exc, 'msg', '') or exc).strip()
        channel = re.escape(str(handle or ''))
        channel_prefix = rf'(?:\s+{channel}:)?' if channel else ''
        return bool(re.fullmatch(rf'(?:ERROR:\s*)?\[kick:live\]{channel_prefix}\s+The channel is not currently live\.?', message, re.IGNORECASE))

    def _extract(self, url):
        try:
            import yt_dlp
        except ImportError as exc:
            raise RuntimeError('yt-dlp indisponível para verificar este canal') from exc
        opts = {'quiet': True, 'no_warnings': True, 'skip_download': True,
                'socket_timeout': 15, 'retries': 0, 'extractor_retries': 0,
                'ignoreerrors': False, 'playlistend': 1}
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)

    def resolve(self, url, platform, handle):
        try:
            info = self._extract(url)
        except Exception as exc:
            classification = classify_extractor_error(exc, platform, handle)
            if classification['kind'] == 'offline' and platform == 'kick':
                # Kick confirms the handle exists, but has no active broadcast.
                return {'channel_key': platform + ':' + handle.casefold(), 'name': handle[:120], 'url': url}
            raise RuntimeError(classification['message'] or 'Não foi possível verificar este canal.') from exc
        if not isinstance(info, dict):
            raise RuntimeError('A plataforma não retornou dados de canal')
        ident = str(info.get('channel_id') or info.get('uploader_id') or handle).strip()
        name = str(info.get('channel') or info.get('uploader') or handle).strip()
        return {'channel_key': platform + ':' + ident.casefold(), 'name': name[:120], 'url': url}

    def inspect(self, channel):
        try:
            info = self._extract(channel['url'])
        except Exception as exc:
            if classify_extractor_error(exc, channel.get('platform'), channel.get('handle'))['kind'] == 'offline':
                return {'online': False}
            raise
        if isinstance(info, dict) and info.get('entries') is not None:
            info = next((x for x in info['entries'] if isinstance(x, dict) and x), None) or {}
        if not isinstance(info, dict):
            raise RuntimeError('Resposta de status inválida')
        live = info.get('is_live') is True or info.get('live_status') == 'is_live'
        if not live:
            status = info.get('live_status')
            if info.get('is_live') is False or status in ('not_live', 'was_live', 'is_upcoming', 'post_live'):
                return {'online': False}
            raise RuntimeError('Status da plataforma não pôde ser validado')
        stream_id = str(info.get('id') or info.get('display_id') or '').strip()
        if not stream_id:
            raise RuntimeError('Transmissão ativa sem identificador estável; captura não iniciada')
        return {'online': True, 'stream_id': stream_id,
                'title': str(info.get('title') or '')[:200],
                'started_at': float(info.get('release_timestamp') or info.get('timestamp') or 0)}


class ChannelMonitor:
    def __init__(self, conn, provider=None, enqueue=None, stop_job=None):
        self.conn = conn
        self.provider = provider or YtDlpProvider()
        self.enqueue = enqueue or (lambda stream: '')
        self.stop_job = stop_job or (lambda jid: None)
        self.lock = __import__('threading').RLock()

    def _dict(self, row):
        return dict(row) if row else None

    def add(self, url, display_name=None, poll_interval=180, min_score=86):
        if type(min_score) is not int or not 0<=min_score<=100:raise ValueError('Escolha uma nota inteira entre 0 e 100')
        parsed = parse_channel_url(url)
        if not isinstance(poll_interval, int) or not 60 <= poll_interval <= 1800:
            raise ValueError('Intervalo de verificação deve ser entre 60 e 1800 segundos')
        resolved = self.provider.resolve(parsed['url'], parsed['platform'], parsed['handle'])
        channel_key = str(resolved.get('channel_key') or '').strip()
        name = str(display_name or resolved.get('name') or parsed['handle']).strip()[:120]
        if not channel_key or not name:
            raise ValueError('Não foi possível resolver a identidade do canal')
        now = time.time()
        cid = uuid.uuid4().hex
        try:
            self.conn.execute('INSERT INTO channels(id,platform,channel_key,handle,url,display_name,enabled,state,poll_interval,next_poll,created,updated,min_score) VALUES(?,?,?,?,?,?,1,\'WAITING\',?,?,?,?,?)',
                              (cid, parsed['platform'], channel_key, parsed['handle'], parsed['url'], name, poll_interval, now, now, now,min_score))
            self.conn.commit()
        except sqlite3.IntegrityError:
            self.conn.rollback()
            raise ValueError('Este canal já está cadastrado') from None
        return self._dict(self.conn.execute('SELECT * FROM channels WHERE id=?', (cid,)).fetchone())

    def check(self, channel_id, now=None):
        now = time.time() if now is None else now
        with self.lock:
            channel = self._dict(self.conn.execute('SELECT * FROM channels WHERE id=?', (channel_id,)).fetchone())
            if not channel or not channel['enabled']:
                return None
            try:
                result = self.provider.inspect(channel)
                if not isinstance(result, dict) or not isinstance(result.get('online'), bool):
                    raise RuntimeError('Provedor retornou estado inválido')
                if not result['online']:
                    self.conn.execute("UPDATE channels SET state='WAITING',last_checked=?,next_poll=?,error='',failures=0,updated=? WHERE id=?",
                                      (now, now + channel['poll_interval'] + random.uniform(0,channel['poll_interval']*.15), now, channel_id))
                    self.conn.commit()
                    return {'state': 'WAITING'}
                sid = str(result.get('stream_id') or '').strip()
                if not sid:
                    raise RuntimeError('Live sem identificador estável; aguardando nova verificação')
                existing = self.conn.execute('SELECT * FROM channel_streams WHERE channel_id=? AND stream_id=?', (channel_id, sid)).fetchone()
                if existing:
                    row = dict(existing)
                    job = self.conn.execute('SELECT state,stop FROM jobs WHERE id=?', (row['job_id'],)).fetchone() if row['job_id'] else None
                    if row['manual_stop']:
                        state = 'LIVE'
                    elif row['state']=='DONE' and job and job['state']=='DONE':
                        # A confirmed ended broadcast is never reopened under the same ID.
                        state='WAITING'
                    elif (row['state'] in ('PAUSED','ERROR') or
                          (job and not job['stop'] and job['state'] in ('DONE','FAILED')) or
                          (row['job_id'] and not job)):
                        # A legacy job that exhausted retries is not a confirmed end.
                        # Requeue the same ID only after the old worker has finished.
                        if not job or job['state'] not in ACTIVE_JOBS:
                            payload = {'channel_id': channel_id, 'channel_key': row['channel_key'],
                                       'channel_name': row['channel_name'], 'platform': row['platform'],
                                       'channel_url': row['channel_url'], 'stream_id': sid,
                                       'title': row['title'], 'started_at': row['started_at'],
                                       'detected_at': row['detected_at'], 'existing_job_id': row['job_id']}
                            job_id = self.enqueue(payload)
                            self.conn.execute("UPDATE channel_streams SET state='QUEUED',job_id=?,error='',updated=? WHERE id=?", (str(job_id or row['job_id']), now, row['id']))
                            state = 'QUEUED'
                        else:
                            state = job['state']
                    else:
                        state = job['state'] if job else row['state']
                    self.conn.execute("UPDATE channels SET state=?,last_checked=?,last_live_at=?,next_poll=?,error='',failures=0,updated=? WHERE id=?",
                                      (state, now, now, now + min(60,channel['poll_interval']) + random.uniform(0,5), now, channel_id))
                    self.conn.commit()
                    return {'state': state, 'stream_id': sid, 'duplicate': True}
                # A different broadcast may appear while the old worker is reconnecting.
                # Let that worker confirm the boundary and finalize before allocating a new job.
                # A stopped legacy connector may never publish its terminal state.
                # Reconcile only an explicitly stopped, stale connector for a different
                # broadcast. Keep resume/stop semantics for the original live and never
                # interfere with an active capture or finalization.
                self.conn.execute(
                    "UPDATE jobs SET state='STOPPED',message=?,updated=? "
                    "WHERE stop=1 AND state='CONNECTING' AND updated<=? AND id IN ("
                    "SELECT job_id FROM channel_streams WHERE channel_id=? AND stream_id<>? AND manual_stop=1)",
                    ('Sessão anterior encerrada; gravações preservadas', now, now-300, channel_id, sid))
                active = self.conn.execute(
                    "SELECT j.state FROM channel_streams cs JOIN jobs j ON j.id=cs.job_id "
                    "WHERE cs.channel_id=? AND j.state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING') "
                    "ORDER BY cs.detected_at DESC LIMIT 1",(channel_id,)).fetchone()
                if active:
                    self.conn.execute("UPDATE channels SET state=?,last_checked=?,last_live_at=?,next_poll=?,error='',failures=0,updated=? WHERE id=?",
                                      (active['state'],now,now,now+15,now,channel_id))
                    self.conn.commit()
                    return {'state':active['state'],'stream_id':sid,'deferred':True}
                payload = {'channel_id': channel_id, 'channel_key': channel['channel_key'],
                           'channel_name': channel['display_name'], 'platform': channel['platform'],
                           'channel_url': channel['url'], 'stream_id': sid,
                           'title': str(result.get('title') or '')[:200],
                           'started_at': float(result.get('started_at') or 0), 'detected_at': now}
                stream_pk = uuid.uuid4().hex
                self.conn.execute('INSERT INTO channel_streams(id,channel_id,channel_key,channel_name,platform,channel_url,stream_id,title,started_at,detected_at,state,updated) VALUES(?,?,?,?,?,?,?,?,?,?,\'QUEUED\',?)',
                                  (stream_pk, channel_id, channel['channel_key'], channel['display_name'], channel['platform'], channel['url'], sid, payload['title'], payload['started_at'], now, now))
                self.conn.execute("UPDATE channels SET state='QUEUED',last_checked=?,last_live_at=?,next_poll=?,error='',failures=0,updated=? WHERE id=?",
                                  (now, now, now + min(60,channel['poll_interval']) + random.uniform(0,5), now, channel_id))
                self.conn.commit()
                try:
                    job_id = self.enqueue(payload)
                except Exception as exc:
                    classification = classify_extractor_error(exc, channel['platform'], channel['handle'])
                    public_error = classification['message'] or 'Não foi possível iniciar a captura. Nova tentativa automática.'
                    self.conn.execute("UPDATE channel_streams SET state='ERROR',error=?,updated=? WHERE id=?", (public_error, time.time(), stream_pk))
                    self.conn.execute("UPDATE channels SET state='ERROR',error=?,updated=? WHERE id=?", (public_error, time.time(), channel_id))
                    self.conn.commit()
                    raise
                self.conn.execute("UPDATE channel_streams SET job_id=?,state='QUEUED',updated=? WHERE id=?", (str(job_id or ''), time.time(), stream_pk))
                self.conn.commit()
                return {'state': 'QUEUED', 'stream_id': sid, 'job_id': job_id}
            except Exception as exc:
                row = self.conn.execute('SELECT failures FROM channels WHERE id=?', (channel_id,)).fetchone()
                failures = min(12, int(row['failures'] if row else 0) + 1)
                classification = classify_extractor_error(exc, channel['platform'], channel['handle'])
                if classification['kind'] == 'transient':
                    base_delay = min(120, 15 * (2 ** min(failures - 1, 4)))
                    delay = min(120, max(12, int(base_delay * random.uniform(0.85, 1.15))))
                    state = 'RECONNECTING'
                    message = 'Verificando conexão. Nova tentativa automática'
                else:
                    delay = channel['poll_interval'] + random.uniform(0, channel['poll_interval'] * 0.15)
                    state = 'ERROR'
                    message = classification['message']
                self.conn.execute("UPDATE channels SET state=?,last_checked=?,next_poll=?,error=?,failures=?,updated=? WHERE id=?",
                                  (state, now, now + delay, message, failures, now, channel_id))
                self.conn.commit()
                raise

    def pause(self, channel_id):
        self.conn.execute("UPDATE channels SET enabled=0,state='PAUSED',updated=? WHERE id=?", (time.time(), channel_id))
        if not self.conn.execute('SELECT changes()').fetchone()[0]:
            raise ValueError('Canal não encontrado')
        jobs = self.conn.execute("SELECT cs.id,cs.job_id FROM channel_streams cs JOIN jobs j ON j.id=cs.job_id WHERE cs.channel_id=? AND cs.job_id!='' AND cs.manual_stop=0 AND j.state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')", (channel_id,)).fetchall()
        for row in jobs:
            self.conn.execute("UPDATE channel_streams SET state='PAUSED',updated=? WHERE id=?", (time.time(), row['id']))
        self.conn.commit()
        for row in jobs:
            self.stop_job(row['job_id'])
        return {'ok': True}

    def resume(self, channel_id):
        cur = self.conn.execute("UPDATE channels SET enabled=1,state='WAITING',next_poll=?,error='',failures=0,updated=? WHERE id=?", (time.time(), time.time(), channel_id))
        if not cur.rowcount:
            raise ValueError('Canal não encontrado')
        self.conn.commit()
        return {'ok': True}

    def stop_current(self, channel_id):
        row = self.conn.execute("SELECT * FROM channel_streams WHERE channel_id=? AND state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING') ORDER BY detected_at DESC LIMIT 1", (channel_id,)).fetchone()
        if not row:
            raise ValueError('Nenhuma captura ativa para parar')
        self.conn.execute("UPDATE channel_streams SET manual_stop=1,state='LIVE',updated=? WHERE id=?", (time.time(), row['id']))
        self.conn.execute("UPDATE channels SET state='LIVE',updated=? WHERE id=?", (time.time(), channel_id))
        self.conn.commit()
        if row['job_id']:
            self.stop_job(row['job_id'])
        return {'ok': True}

    def remove(self, channel_id, confirm=False):
        if confirm is not True:
            raise ValueError('Confirmação necessária para remover o canal')
        self.pause(channel_id)
        self.conn.execute('DELETE FROM channels WHERE id=?', (channel_id,))
        self.conn.commit()
        return {'ok': True}

    def edit(self, channel_id, url):
        parsed = parse_channel_url(url)
        resolved = self.provider.resolve(parsed['url'], parsed['platform'], parsed['handle'])
        if self.conn.execute("SELECT 1 FROM channel_streams cs JOIN jobs j ON j.id=cs.job_id WHERE cs.channel_id=? AND j.state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING')", (channel_id,)).fetchone():
            raise ValueError('Pause o canal e finalize a captura antes de alterar o endereço')
        channel_key = str(resolved.get('channel_key') or '').strip()
        if not channel_key:
            raise ValueError('Não foi possível resolver a identidade do canal')
        try:
            cur = self.conn.execute("UPDATE channels SET platform=?,channel_key=?,handle=?,url=?,display_name=?,state='WAITING',next_poll=?,error='',failures=0,updated=? WHERE id=?",
                                    (parsed['platform'], channel_key, parsed['handle'], parsed['url'], str(resolved.get('name') or parsed['handle'])[:120], time.time(), time.time(), channel_id))
            if not cur.rowcount:
                raise ValueError('Canal não encontrado')
            self.conn.commit()
        except sqlite3.IntegrityError:
            self.conn.rollback()
            raise ValueError('Esse endereço já está cadastrado em outro canal') from None
        return {'ok': True}

    def rename(self, channel_id, name):
        name = str(name or '').strip()[:120]
        if not 1 <= len(name) <= 120:
            raise ValueError('Nome deve ter entre 1 e 120 caracteres')
        cur = self.conn.execute('UPDATE channels SET display_name=?,updated=? WHERE id=?', (name, time.time(), channel_id))
        if not cur.rowcount:
            raise ValueError('Canal não encontrado')
        self.conn.commit()
        return {'ok': True, 'name': name}

    def list(self):
        rows = self.conn.execute('''SELECT c.*,
          (SELECT cs.stream_id FROM channel_streams cs WHERE cs.channel_id=c.id ORDER BY cs.detected_at DESC LIMIT 1) current_stream_id,
          (SELECT cs.job_id FROM channel_streams cs WHERE cs.channel_id=c.id ORDER BY cs.detected_at DESC LIMIT 1) current_job_id,
          (SELECT COUNT(*) FROM clips cl JOIN channel_streams cs ON cs.job_id=cl.job_id WHERE cs.channel_id=c.id) clip_count
          FROM channels c ORDER BY c.created''').fetchall()
        output = []
        for item in rows:
            item = dict(item)
            if item.get('enabled') and item.get('state') == 'ERROR' and item.get('error'):
                legacy = str(item['error']).strip()
                kick_prefix = r'(?:ERROR:\s*)?\[kick:live\]'
                handle = re.escape(str(item.get('handle') or ''))
                if item.get('platform') == 'kick' and handle and re.fullmatch(
                        rf'{kick_prefix}\s+{handle}:\s+The channel is not currently live\.?',
                        legacy, re.IGNORECASE):
                    item['state'], item['error'] = 'WAITING', ''
                else:
                    classification = classify_extractor_error(RuntimeError(legacy), item.get('platform'), item.get('handle'))
                    if classification['kind'] == 'transient':
                        item['state'] = 'RECONNECTING'
                        item['error'] = 'Verificando conexão. Nova tentativa automática'
                    elif classification['kind'] == 'permanent':
                        item['error'] = classification['message']
                    else:
                        item['error'] = classification['message']
            if item.get('current_job_id'):
                job = self.conn.execute('SELECT state,seconds,message FROM jobs WHERE id=?', (item['current_job_id'],)).fetchone()
                if job and item['enabled']:
                    item['capture_seconds'] = job['seconds']
                    if job['state'] in ACTIVE_JOBS:
                        # All screens use the actual worker state, not an extractor error
                        # or the historical channel_streams state.
                        item['state'] = job['state']
                        item['job_message'] = job['message']
                        item['error'] = ''
                    elif item.get('state') not in ('LIVE','PAUSED','ERROR','RECONNECTING'):
                        item['state'] = 'WAITING'
            output.append(item)
        return output
