"""Studio links for public Brazilian charts/editorial inspiration, not reusable assets."""
import json
import threading
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

APPLE = 'https://rss.marketingtools.apple.com/api/v2/br/music/most-played/10/songs.json'
ITUNES = 'https://itunes.apple.com/br/rss/topsongs/limit=10/json'
NEWS = 'https://news.google.com/rss/search?q=meme%20viral%20TikTok%20when%3A7d&hl=pt-BR&gl=BR&ceid=BR:pt-419'
TIKTOK = 'https://ads.tiktok.com/creative/creativeCenter/trends?countryCode=BR&period=7'
SOURCES = {'musicas': APPLE, 'referencias': NEWS}
MAX_BYTES = 256 * 1024
TTL = 1800
RETRY = 900
KEEP = 7 * 86400


def label(value, limit):
    if not isinstance(value, str):
        return ''
    return ' '.join(value.split())[:limit]


def link(value, host, paths):
    if not isinstance(value, str) or not 0 < len(value) <= 1400:
        return ''
    if any(ord(c) < 33 or ord(c) == 127 for c in value) or '\\' in value:
        return ''
    try:
        u = urlsplit(value)
    except ValueError:
        return ''
    if u.scheme != 'https' or u.netloc != host or not u.path.startswith(paths):
        return ''
    return value


def parse_music(raw):
    feed = json.loads(raw).get('feed')
    if not isinstance(feed, dict) or feed.get('country') != 'br' or not isinstance(feed.get('results'), list):
        raise ValueError('Feed musical fora do formato esperado')
    rows = []
    seen = set()
    for obj in feed['results'][:30]:
        if not isinstance(obj, dict):
            continue
        title = label(obj.get('name'), 160)
        url = link(obj.get('url'), 'music.apple.com', ('/br/song/', '/br/album/'))
        if not title or not url or url in seen:
            continue
        seen.add(url)
        rows.append({'title': title, 'source': label(obj.get('artistName'), 110), 'url': url})
    return rows[:10]


def parse_itunes(raw):
    feed = json.loads(raw).get('feed')
    if not isinstance(feed, dict) or feed.get('id') != {'label': ITUNES}:
        raise ValueError('Feed iTunes fora do formato esperado')
    entries = feed.get('entry', [])
    if not isinstance(entries, list):
        raise ValueError('Feed iTunes fora do formato esperado')
    def field(obj, name):
        row = obj.get(name)
        return row.get('label') if isinstance(row, dict) else None
    rows = []
    seen = set()
    for item in entries[:30]:
        if not isinstance(item, dict):
            continue
        title = label(field(item, 'im:name'), 160)
        url = link(field(item, 'id'), 'music.apple.com', ('/br/song/', '/br/album/'))
        if not title or not url or url in seen:
            continue
        seen.add(url)
        rows.append({'title': title, 'source': label(field(item,'im:artist'), 110), 'url': url})
    return rows[:10]


def fetch_music(fetch):
    try:
        return parse_music(fetch(APPLE)), 'apple_music'
    except HTTPError as exc:
        if exc.code not in (500, 502, 504) or (exc.headers and exc.headers.get('Retry-After')):
            raise
        exc.close()
    except (TimeoutError, OSError):
        pass
    return parse_itunes(fetch(ITUNES)), 'itunes'


def utc_timestamp(raw):
    try:
        out = parsedate_to_datetime(raw)
        return int(out.timestamp()) if out.tzinfo else None
    except (TypeError, ValueError, OverflowError, AttributeError, OSError):
        return None


def parse_news(raw):
    upper = raw.upper()
    if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ValueError('RSS fora do formato esperado')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError('RSS fora do formato esperado') from exc
    channel = root.find('./channel')
    if root.tag != 'rss' or channel is None:
        raise ValueError('RSS fora do formato esperado')
    rows = []
    seen = set()
    for item in channel.findall('./item')[:40]:
        title = label(item.findtext('title'), 180)
        url = link(item.findtext('link'), 'news.google.com', ('/rss/articles/',))
        if not title or not url or url in seen:
            continue
        seen.add(url)
        row = {'title': title, 'source': label(item.findtext('source'), 90), 'url': url}
        pub = utc_timestamp(item.findtext('pubDate'))
        if pub is not None:
            row['published'] = pub
        rows.append(row)
    return rows[:8]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def download(url, open_request=None):
    if url not in (*SOURCES.values(), ITUNES):
        raise ValueError('Fonte fora do catálogo público')
    req = Request(url, headers={'User-Agent': 'CortaLive-Studio/1.0 (public feed reader)',
                                'Accept': 'application/json, application/rss+xml, application/xml, text/xml'})
    with (open_request or build_opener(NoRedirect).open)(req, timeout=5) as r:
        if r.geturl() != url:
            raise ValueError('Redirecionamento não autorizado')
        raw = r.read(MAX_BYTES + 1)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError('Resposta indisponível ou acima do limite')
    return raw


def retry_at(exc, now):
    if isinstance(exc, HTTPError) and exc.code in (429, 503):
        raw = exc.headers.get('Retry-After') if exc.headers else None
        try:
            return max(now + RETRY, now + int(raw))
        except (TypeError, ValueError):
            when = utc_timestamp(raw)
            if when is not None:
                return max(now + RETRY, when)
    return now + RETRY


def _saved_items(kind, value):
    if not isinstance(value, list):
        return []
    host, paths = (('music.apple.com', ('/br/song/', '/br/album/')) if kind == 'musicas'
                   else ('news.google.com', ('/rss/articles/',)))
    rows = []
    for obj in value[:10]:
        if not isinstance(obj, dict):
            continue
        url = link(obj.get('url'), host, paths)
        title = label(obj.get('title'), 180)
        if not url or not title:
            continue
        row = {'title': title, 'source': label(obj.get('source'), 110), 'url': url}
        if type(obj.get('published')) is int:
            row['published'] = obj['published']
        rows.append(row)
    return rows


class TrendsCache:
    def __init__(self, data, now=time.time):
        self.file = Path(data) / 'studio-trends-cache.json'
        self._now = now
        self._lock = threading.Lock()
        self._items = {}
        self._busy = ()
        try:
            with self.file.open('rb') as f:
                saved = json.loads(f.read(MAX_BYTES))
            for kind in SOURCES:
                row = saved.get(kind)
                if not isinstance(row, dict):
                    continue
                self._items[kind] = {
                    'items': _saved_items(kind, row.get('items')),
                    'checked_at': row.get('checked_at') if type(row.get('checked_at')) is int else None,
                    'retry_at': row.get('retry_at') if type(row.get('retry_at')) is int else 0,
                    'failed': row.get('failed') is True,
                    'chart': 'itunes' if row.get('chart') == 'itunes' else 'apple_music',
                }
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def refresh_due(self):
        with self._lock:
            if self._busy:
                return False
            now = int(self._now())
            self._busy = tuple(k for k in SOURCES if now >= self._items.get(k, {}).get('retry_at', 0))
            return bool(self._busy)

    def _persist(self):
        temp = None
        try:
            with NamedTemporaryFile('w', encoding='utf-8', dir=self.file.parent, prefix='.studio-trends-', delete=False) as f:
                temp = Path(f.name)
                json.dump(self._items, f, ensure_ascii=False, separators=(',', ':'))
            temp.replace(self.file)
        except OSError:
            pass
        finally:
            if temp:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass

    def refresh(self, fetch=download):
        try:
            for kind in self._busy:
                try:
                    chart = None
                    if kind == 'musicas':
                        parsed, chart = fetch_music(fetch)
                    else:
                        parsed = parse_news(fetch(SOURCES[kind]))
                except (OSError, ValueError, TypeError, AttributeError, OverflowError) as exc:
                    now = int(self._now())
                    retry = retry_at(exc, now)
                    if isinstance(exc, HTTPError):
                        exc.close()
                    with self._lock:
                        existing = self._items.get(kind, {})
                        self._items[kind] = {**existing, 'failed': True, 'retry_at': retry}
                        self._persist()
                else:
                    now = int(self._now())
                    with self._lock:
                        self._items[kind] = {'items': parsed, 'checked_at': now, 'retry_at': now + TTL, 'failed': False, 'chart': chart}
                        self._persist()
        finally:
            with self._lock:
                self._busy = ()

    def readback(self):
        now = int(self._now())
        with self._lock:
            out = {}
            for kind in SOURCES:
                row = self._items.get(kind, {})
                checked = row.get('checked_at')
                items = row.get('items', [])
                if checked is None or now - checked > KEEP:
                    state = 'loading' if kind in self._busy else 'unavailable'
                    checked, items = None, []
                elif row.get('failed') or now - checked > TTL:
                    state = 'stale'
                else:
                    state = 'current' if items else 'empty'
                out[kind] = {'state': state, 'checked_at': checked, 'items': items}
                if kind == 'musicas':
                    out[kind]['chart'] = row.get('chart') or 'apple_music'
            return {'sources': out, 'refreshing': bool(self._busy), 'creative_center': TIKTOK, 'refresh_seconds': TTL}

    def snapshot(self):
        if self.refresh_due():
            try:
                threading.Thread(target=self.refresh, name='studio-public-trends', daemon=True).start()
            except RuntimeError:
                with self._lock:
                    self._busy = ()
        return self.readback()


@lru_cache(maxsize=4)
def get_cache(data):
    return TrendsCache(data)


_factory_lock = threading.Lock()


def payload(data):
    with _factory_lock:
        cache = get_cache(Path(data))
    return cache.snapshot()
