"""Resolve a clip's streamer identity from its exact parent capture."""
from __future__ import annotations

import math
import re
from urllib.parse import urlsplit

_HOST_PLATFORMS={
    "kick.com":"kick", "twitch.tv":"twitch", "youtube.com":"youtube",
    "youtu.be":"youtube", "tiktok.com":"tiktok",
}

def _clean(value,limit=100):
    text=str(value or "").strip()
    return text[:limit] if text and not any(ord(c)<32 for c in text) else ""

def _platform(value):
    value=str(value or "").strip().lower()
    return value if value in {"kick","twitch","youtube","tiktok"} else ""

def _url_identity(url):
    try:
        parsed=urlsplit(str(url or ""))
        if parsed.scheme!="https" or parsed.username or parsed.password or parsed.port not in (None,443):return "",""
        host=(parsed.hostname or "").lower()
        platform=next((v for domain,v in _HOST_PLATFORMS.items() if host==domain or host.endswith("."+domain)),"")
        parts=[part for part in parsed.path.split("/") if part]
        name=""
        if platform in ("kick","twitch") and len(parts)==1 and parts[0].lower() not in {"clips","videos","directory","categories","search"}:
            name=parts[0]
        elif platform=="tiktok" and parts and parts[0].startswith("@"):
            name=parts[0][1:]
        elif platform=="youtube" and parts:
            if parts[0].startswith("@") and (len(parts)==1 or parts[1]=="live"):name=parts[0][1:]
            elif parts[0] in ("channel","c","user") and len(parts)>1:name=parts[1]
        if name and not re.fullmatch(r"[A-Za-z0-9_.-]{2,70}",name):name=""
        return name,platform
    except (TypeError,ValueError):
        return "",""

def resolve_clip_source(stream=None,job_url="",job_platform=""):
    """Return only source fields supported by channel metadata or parent URL."""
    stream=dict(stream or {})
    url_name,url_platform=_url_identity(job_url)
    platform=_platform(stream.get("platform")) or _platform(job_platform) or url_platform
    name=_clean(stream.get("channel_name"),70) or url_name
    date=stream.get("started_at") or stream.get("detected_at") or 0
    try:
        date=float(date)
        if not math.isfinite(date) or date<0:date=0
    except (TypeError,ValueError,OverflowError):date=0
    return {
        "source_channel_id":_clean(stream.get("channel_id"),160),
        "source_name":name,
        "source_platform":platform,
        "source_stream_id":_clean(stream.get("stream_id"),160),
        "source_date":date,
    }
