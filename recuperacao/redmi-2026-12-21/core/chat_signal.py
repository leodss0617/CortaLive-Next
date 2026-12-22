"""Optional local signal from chat already visible in the captured video.

No platform connection, identities, messages, or crops are persisted.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
from threading import BoundedSemaphore
import time
import unicodedata

WIDTH, HEIGHT = 1280, 720
REGION = 392
REGEX = re.compile(r"^\s*[@#]?([\w][\w.\-]{1,24})\s*:\s*(.{3,170})$", re.UNICODE)
REACTION = re.compile(
    r"\b(?:que (?:virada|jogada|isso|loucura|medo|susto|erro|momento|final|surpresa|golaço)|"
    r"não (?:acredito|esperava|é possível)|impossível|brabo|genial|perdeu|ganhou|virou|"
    r"essa foi|eu não tanko|meu deus|por essa eu não|plot twist|não tankei|deu certo|"
    r"sensacional|caramba|what a|no way|unbelievable|clutch|what just happened)\b")
SPAM = re.compile(r"https?://|www\.|(?:^|\s)![\w]+|(?:^|\s)(?:bot|pix|sorteio|inscreva-se)(?:\s|$)")
_EXCLUDE = {"nightbot", "moobot", "streamelements", "streamlabs", "fossabot",
            "wizebot", "bot", "youtube", "tiktok", "system", "volume", "live", "fps"}
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cortalive-screen-chat")
_SLOTS = BoundedSemaphore(2)


def _normal(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def parse_rows(text):
    """Accept only visible author:message rows, not free text, emoji walls or commands."""
    found = {}
    for raw in str(text).splitlines()[:72]:
        m = REGEX.fullmatch(_normal(raw))
        if not m:
            continue
        author, message = m.groups()
        if author in _EXCLUDE or author.isdecimal() or not any(c.isalpha() for c in author):
            continue
        if SPAM.search(message) or re.search(r"(.)\1{6}", message):
            continue
        words = re.findall(r"[^\W\d_]+", message)
        if len(words) < 2 or not any(len(w) >= 3 for w in words):
            continue
        normalized = " ".join(words)
        if len(set(words)) < len(words)*.5:
            continue
        found[(author, normalized)] = bool(REACTION.search(normalized))
    return found


def summarize_frames(texts):
    """Find actual scrolling in a stable panel; report only aggregate distinct counts."""
    frames = [parse_rows(x) for x in texts]
    if len(frames) != 3 or any(len(frame) < 4 or len({r[0] for r in frame}) < 3 for frame in frames):
        return None
    if not all(len(a.keys() & b.keys()) >= 2 for a,b in zip(frames,frames[1:])):
        return None
    seen = set(frames[0])
    new = {}
    for frame in frames[1:]:
        new.update((row,reactive) for row,reactive in frame.items() if row not in seen)
        seen.update(frame)
    # Each person and each normalized message may count only once. A group
    # repeating a pasted phrase or one prolific poster cannot make a burst.
    people, phrases = set(), set()
    for (author,phrase), reacts in new.items():
        if reacts and author not in people and phrase not in phrases:
            people.add(author);phrases.add(phrase)
    return len({a for a,_ in new}), len(people)


@lru_cache(maxsize=1)
def _tools():
    if os.environ.get("CORTALIVE_SCREEN_CHAT", "1") == "0":
        return None
    ffmpeg, tesseract = shutil.which("ffmpeg"), shutil.which("tesseract")
    if not ffmpeg or not tesseract:
        return None
    home = Path(os.environ.get("CORTALIVE_PUBLISHER_HOME", Path.home()/".cortalive-publisher-local"))
    tessdata = home/"models"/"tessdata"
    lang = ["--tessdata-dir", str(tessdata), "-l", "por"] if (tessdata/"por.traineddata").is_file() else ["-l", "eng"]
    return ffmpeg, tesseract, lang


def _run(args, deadline, data=None):
    remaining = deadline-time.monotonic()
    if remaining <= .2:
        return None
    # Restrict OCR's OpenMP and give normal capture/render CPU preference.
    nice = shutil.which("nice")
    try:
        result = subprocess.run(([nice, "-n", "12"] if nice else []) + args,
                                input=data, capture_output=True, check=True,
                                timeout=min(3.0, remaining),
                                env={**os.environ, "OMP_THREAD_LIMIT":"1"})
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout


def _crop(frame, x):
    top, bottom = 52, 686
    body = b"".join(frame[y*WIDTH+x:y*WIDTH+x+REGION] for y in range(top,bottom))
    return f"P5\n{REGION} {bottom-top}\n255\n".encode()+body


def inspect(path, duration):
    tools = _tools()
    if not tools or duration < 15 or duration > 50:
        return {}
    ffmpeg, tess, lang = tools
    deadline = time.monotonic()+9
    try:
        source = Path(path)
        before = source.stat()
        command = [ffmpeg,"-v","error","-nostdin","-filter_threads","1","-threads","1",
                   "-skip_frame","nokey","-i",str(source),"-an","-vf",
                   f"fps=1/{duration/3.2:.3f},scale={WIDTH}:{HEIGHT}:flags=fast_bilinear,format=gray",
                   "-frames:v","3","-threads","1","-f","rawvideo","pipe:1"]
        raw = _run(command, deadline)
        count = WIDTH*HEIGHT
        after = source.stat()
        if raw is None or len(raw) != count*3 or (after.st_size, after.st_mtime_ns)!=(before.st_size,before.st_mtime_ns):
            return {}
    except OSError:
        return {}
    frames = [memoryview(raw)[count*i:count*(i+1)] for i in range(3)]
    # An exactly repeated frame (e.g. frozen feed or keyframe duplicate)
    # provides no activity evidence.
    if len({hashlib.blake2s(frame,digest_size=8).digest() for frame in frames}) < 3:
        return {}
    output = {}
    for side,x in (("right",WIDTH-REGION),("left",0)):
        t = []
        for frame in frames:
            got = _run([tess,"stdin","stdout",*lang,"--psm","6"], deadline, _crop(frame,x))
            if got is None:
                break
            t.append(got.decode("utf-8","replace"))
            if len(parse_rows(t[-1])) < 4:
                break
        counts = summarize_frames(t)
        if counts is not None:
            output[side] = counts
    return output


class ScreenChat:
    """Read asynchronously; write at most a bounded rank bonus per segment."""
    def __init__(self):
        self.pending = deque()
        self.baseline = {"right":deque(maxlen=12), "left":deque(maxlen=12)}
        self.connection = None

    def submit(self, record):
        if not _tools() or len(self.pending) >= 2 or not _SLOTS.acquire(blocking=False):
            return
        try:
            f = _EXECUTOR.submit(inspect, record["path"], float(record["dur"]))
        except (RuntimeError, TypeError, ValueError):
            _SLOTS.release()
            return
        f.add_done_callback(lambda _: _SLOTS.release())
        self.pending.append((f, record, time.monotonic()))

    def collect(self, connection):
        if connection != self.connection:
            self.connection = connection
            for queue in self.baseline.values():
                queue.clear()
        while self.pending and self.pending[0][0].done():
            future, record, at = self.pending.popleft()
            if record.get("connection") != connection or time.monotonic()-at > 60:
                continue
            try:
                measurements = future.result()
            except (OSError, RuntimeError, TypeError, ValueError):
                continue
            best = 0
            for side,(unique, reactive) in measurements.items():
                values = self.baseline[side]
                if len(values) >= 4 and unique >= 4 and reactive >= 4 and reactive >= unique*.35:
                    ordinary = statistics.median(values)
                    if reactive >= max(4, ordinary*1.8, ordinary+3):
                        best = max(best, min(4, 1 + int(reactive-ordinary)//2))
                values.append(reactive)
            if best:
                record["chat_rank_bonus"] = best


def rank_bonus(segment):
    value = segment.get("chat_rank_bonus")
    return min(value, 4) if type(value) is int and value > 0 else 0
