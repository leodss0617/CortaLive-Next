"""Public recent uploads for opt-in, external playback. No media or embed prefetch."""
import datetime as dt
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, build_opener
from .studio_trends import NoRedirect, label, retry_at

CHANNELS = {
    'UC1-bRD3yNgM91Olr-3wbmwQ': 'Memes BR',
    'UC4FIyUUYuyZQFP5nitF4UUQ': '100TÉDIO MEMES',
}
ATOM = '{http://www.w3.org/2005/Atom}'
YT = '{http://www.youtube.com/xml/schemas/2015}'
VIDEO_ID = re.compile('[A-Za-z0-9_-]{11}')
LIMIT = 220 * 1024
FRESH = 1800
RECENT = 14 * 86400


def _watch(ident):
    return 'https://www.youtube.com/watch?v=' + ident


def _row(ch, ident, title, date, now):
    title = label(title, 160)
    if not title or not isinstance(ident, str) or not VIDEO_ID.fullmatch(ident):
        return None
    if type(date) is not int or not now - RECENT <= date <= now + 120:
        return None
    return {'video_id': ident, 'source': CHANNELS[ch], 'title': title,
            'published': date, 'url': _watch(ident), 'channel_id': ch}


def parse_atom(raw, ch, now):
    upper = raw.upper()
    if ch not in CHANNELS or b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ValueError('Fonte de vídeo inválida')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError('Fonte de vídeo inválida') from exc
    if root.tag != ATOM + 'feed':
        raise ValueError('Fonte de vídeo inválida')
    rows = {}
    for el in root.findall(ATOM + 'entry')[:22]:
        if el.findtext(YT + 'channelId') != ch:
            continue
        try:
            date = dt.datetime.fromisoformat(el.findtext(ATOM + 'published') or '')
            date = int(date.timestamp()) if date.tzinfo else None
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        row = _row(ch, el.findtext(YT + 'videoId'), el.findtext(ATOM + 'title'), date, now)
        if row:
            rows.setdefault(row['video_id'], row)
    return sorted(rows.values(), key=lambda r: -r['published'])[:5]


def download(ch):
    if ch not in CHANNELS:
        raise ValueError('Canal fora da lista')
    url = 'https://www.youtube.com/feeds/videos.xml?channel_id=' + ch
    req = Request(url, headers={'User-Agent':'CortaLive-Studio/1.0 (public feed reader)',
                                'Accept':'application/atom+xml,application/xml,text/xml'})
    with build_opener(NoRedirect).open(req, timeout=5) as r:
        if r.geturl() != url:
            raise ValueError('Redirecionamento inesperado')
        data = r.read(LIMIT + 1)
    if not data or len(data) > LIMIT:
        raise ValueError('Resposta de feed indisponível')
    return data


class MemeCache:
    def __init__(self, data, now=time.time):
        self.file = Path(data) / 'studio-memes-cache.json'
        self._now = now
        self._lock = threading.Lock()
        self._busy = ()
        self._feeds = {}
        try:
            with self.file.open('rb') as f:
                obj = json.loads(f.read(LIMIT))
            for ch in CHANNELS:
                prior = obj.get(ch)
                if not isinstance(prior, dict):
                    continue
                ts, retry = prior.get('checked_at'), prior.get('retry_at')
                rows = prior.get('items')
                self._feeds[ch] = {'items': rows[:5] if isinstance(rows, list) else [],
                                   'checked_at': ts if type(ts) is int else None,
                                   'retry_at': retry if type(retry) is int else 0,
                                   'failed': prior.get('failed') is True}
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def reserve(self):
        with self._lock:
            if self._busy:
                return False
            now = int(self._now())
            self._busy = tuple(ch for ch in CHANNELS if self._feeds.get(ch, {}).get('retry_at', 0) <= now)
            return bool(self._busy)

    def _persist(self):
        tmp = None
        try:
            with NamedTemporaryFile('w', encoding='utf-8', dir=self.file.parent, prefix='.studio-memes-', delete=False) as f:
                tmp = Path(f.name)
                json.dump(self._feeds, f, ensure_ascii=False, separators=(',', ':'))
            tmp.replace(self.file)
        except OSError:
            pass
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def refresh(self, fetch=download):
        try:
            for ch in self._busy:
                now = int(self._now())
                try:
                    rows = parse_atom(fetch(ch), ch, now)
                except (OSError, ValueError, TypeError, AttributeError, OverflowError) as exc:
                    delay = retry_at(exc, now)
                    if isinstance(exc, HTTPError):
                        exc.close()
                    with self._lock:
                        self._feeds[ch] = {**self._feeds.get(ch, {}), 'failed': True, 'retry_at': delay}
                        self._persist()
                else:
                    with self._lock:
                        self._feeds[ch] = {'items': rows, 'checked_at': now, 'failed': False, 'retry_at':now+FRESH}
                        self._persist()
        finally:
            with self._lock:
                self._busy = ()

    def readback(self):
        with self._lock:
            now = int(self._now())
            rows = {}
            checked = []
            missing = 0
            for ch in CHANNELS:
                group = self._feeds.get(ch, {})
                date = group.get('checked_at')
                if type(date) is not int or now - date > RECENT:
                    missing += 1
                    continue
                checked.append(date)
                if group.get('failed') or now - date > FRESH:
                    missing += 1
                for row in group.get('items', []):
                    if not isinstance(row, dict):
                        continue
                    safe = _row(ch, row.get('video_id'), row.get('title'), row.get('published'), now)
                    if safe:
                        rows.setdefault(safe['video_id'], safe)
            items = sorted(rows.values(),key=lambda r: -r['published'])[:8]
            if not checked:
                state = 'loading' if self._busy else 'unavailable'
            elif missing:
                state = 'partial' if missing < len(CHANNELS) else 'stale'
            else:
                state = 'current' if items else 'empty'
            return {'state':state,'checked_at':min(checked) if checked else None,
                    'items':items, 'refreshing':bool(self._busy)}

    def snapshot(self):
        if self.reserve():
            try:
                threading.Thread(target=self.refresh,daemon=True,name='studio-recent-memes').start()
            except RuntimeError:
                with self._lock:
                    self._busy = ()
        return self.readback()


@lru_cache(maxsize=4)
def _cache(data):
    return MemeCache(data)

_lock = threading.Lock()


def payload(data):
    with _lock:
        cache = _cache(Path(data))
    return cache.snapshot()
