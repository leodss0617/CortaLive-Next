"""Authenticated HTTPS client for the Termux-to-VPS hybrid contract."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class HybridTransportError(RuntimeError):
    def __init__(self, code, retryable=True):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class HybridClient:
    MAX_BYTES = 32 * 1024 * 1024
    PART_BYTES = 4 * 1024 * 1024

    def __init__(self, endpoint, token, timeout=45):
        parsed = urlsplit(str(endpoint or "").rstrip("/"))
        local = parsed.hostname in ("127.0.0.1", "::1", "localhost")
        if (parsed.scheme != "https" and not (parsed.scheme == "http" and local)):
            raise ValueError("Motor híbrido exige HTTPS")
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
            raise ValueError("Endereço do motor híbrido inválido")
        if not isinstance(token, str) or not 16 <= len(token) <= 256 or any(c.isspace() for c in token):
            raise ValueError("Pareamento do motor híbrido inválido")
        self.origin = parsed.geturl().rstrip("/")
        self.token = token
        self.timeout = max(3, min(90, int(timeout)))

    @staticmethod
    def _id(value):
        if not re.fullmatch(r"[a-f0-9]{32}", str(value or "")):
            raise ValueError("ID de clipe inválido")

    def _request_part(self, path, body, headers):
        """Use 100-continue so early VPS rejections are read before sending a part."""
        curl=shutil.which("curl")
        if not curl:
            raise HybridTransportError("REMOTE_UNAVAILABLE")
        with tempfile.TemporaryFile(mode="w+b") as config:
            # Keep authorization out of the process command line and the logs.
            for key,value in headers.items():
                if not re.fullmatch(r"[A-Za-z0-9-]+",key) or "\r" in value or "\n" in value:
                    raise HybridTransportError("INVALID_REMOTE_REQUEST", False)
                config.write(("header = "+json.dumps(key+": "+value)+"\n").encode())
            config.flush();config.seek(0)
            argv=[curl,"--disable","--config","/proc/self/fd/"+str(config.fileno()),
                  "--silent","--show-error","--http1.1","--proto","=http,https",
                  "--connect-timeout",str(min(10,self.timeout)),"--max-time",str(self.timeout),
                  "--expect100-timeout","4","--max-filesize","65536",
                  "--header","Expect: 100-continue","--data-binary","@-",
                  "--write-out","\n%{response_code}","--url",self.origin+path]
            try:
                p=subprocess.run(argv,input=body,capture_output=True,
                                 pass_fds=(config.fileno(),), timeout=self.timeout+2)
            except (OSError, subprocess.TimeoutExpired):
                raise HybridTransportError("REMOTE_UNAVAILABLE") from None
        if p.returncode:
            raise HybridTransportError("REMOTE_UNAVAILABLE")
        raw,sep,code=p.stdout.rpartition(b"\n")
        if not sep or not re.fullmatch(rb"[0-9]{3}",code) or len(raw)>65536:
            raise HybridTransportError("INVALID_REMOTE_RESPONSE",False)
        status=int(code)
        if not 200<=status<300:
            raise HybridTransportError("HTTP_"+str(status),status in (408,425,429,500,502,503,504))
        try:
            payload=json.loads(raw.decode("utf-8"))
            if not isinstance(payload,dict):
                raise ValueError("object required")
            return payload
        except (UnicodeError,ValueError):
            raise HybridTransportError("INVALID_REMOTE_RESPONSE",False) from None

    def _request(self, method, path, body=None, headers=None):
        request_headers = {"Authorization": "Bearer " + self.token,
                           "X-CortaLive-Hybrid-Protocol": "1",
                           "Accept": "application/json"}
        request_headers.update(headers or {})
        if method=="POST" and request_headers.get("Content-Type")=="application/octet-stream" and shutil.which("curl"):
            return self._request_part(path,body,request_headers)
        request = Request(self.origin + path, data=body, headers=request_headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(65536)
                if not raw:
                    return {"ok": True}
                value = json.loads(raw.decode("utf-8"))
                if not isinstance(value, dict):
                    raise HybridTransportError("INVALID_REMOTE_RESPONSE", False)
                return value
        except HTTPError as exc:
            if exc.code == 410 and path.startswith("/api/hybrid/candidates/"):
                try:
                    value=json.loads(exc.read(4096).decode("utf-8"))
                    if isinstance(value,dict) and value.get("state")=="DELETED":return value
                except (OSError,UnicodeError,ValueError):pass
                finally:exc.close()
            code=exc.code
            exc.close()
            # Do not retain response bodies; proxies may include request metadata.
            raise HybridTransportError("HTTP_" + str(code), code in (408, 425, 429, 500, 502, 503, 504)) from None
        except (URLError, TimeoutError, OSError, http.client.HTTPException):
            raise HybridTransportError("REMOTE_UNAVAILABLE") from None
        except (UnicodeError, ValueError):
            raise HybridTransportError("INVALID_REMOTE_RESPONSE", False) from None

    def upload_candidate(self, clip_id, source_digest, revision, media_path, metadata, progress=None):
        self._id(clip_id)
        if not re.fullmatch(r"[a-f0-9]{64}", str(source_digest or "")):
            raise ValueError("Hash de origem inválido")
        if type(revision) is not int or revision < 1:
            raise ValueError("Revisão inválida")
        if not isinstance(metadata, dict) or metadata.get("media_consent") is not True:
            raise ValueError("Consentimento explícito de mídia necessário")
        path=Path(media_path)
        if path.is_symlink() or not path.is_file():raise ValueError("Proxy indisponível ou fora do limite")
        before=path.stat();total_size=before.st_size
        if not 1<=total_size<=self.MAX_BYTES:raise ValueError("Proxy indisponível ou fora do limite")
        media_digest=hashlib.sha256()
        with path.open("rb") as stream:
            while block:=stream.read(256*1024):media_digest.update(block)
        media_hash=media_digest.hexdigest()
        if (path.stat().st_size,path.stat().st_mtime_ns)!=(before.st_size,before.st_mtime_ns):
            raise HybridTransportError("LOCAL_MEDIA_CHANGED",False)
        part_count=(total_size+self.PART_BYTES-1)//self.PART_BYTES
        base="/api/hybrid/candidates/"+clip_id
        query=f"?source_digest={source_digest}&revision={revision}&total_size={total_size}&part_count={part_count}"
        state=self._request("GET",base+"/upload"+query)
        if state.get("complete") is True:
            return self.candidate_status(clip_id)
        remote_parts=state.get("parts",{})
        if not isinstance(remote_parts,dict):raise HybridTransportError("INVALID_UPLOAD_STATE",False)
        payload={key:metadata[key] for key in
                 ("title","source_name","source_platform","score","duration","transcript",
                  "source_job_id","sequence_start","sequence_connection","capture_accepted") if key in metadata}
        payload["source_digest"]=source_digest
        encoded=base64.urlsafe_b64encode(json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode()).decode().rstrip("=")
        sent=0
        with path.open("rb") as stream:
            for index in range(part_count):
                part=stream.read(min(self.PART_BYTES,total_size-index*self.PART_BYTES))
                if not part:raise HybridTransportError("LOCAL_MEDIA_CHANGED",False)
                part_hash=hashlib.sha256(part).hexdigest()
                existing=remote_parts.get(str(index))
                if isinstance(existing,dict):
                    if existing.get("sha256")!=part_hash or existing.get("size")!=len(part):
                        raise HybridTransportError("REMOTE_PART_CONFLICT",False)
                    sent+=len(part)
                    if progress:progress(sent,total_size)
                    continue
                headers={"Content-Type":"application/octet-stream","Content-Length":str(len(part)),
                    "X-CortaLive-Media-Consent":"yes","X-CortaLive-Source-Digest":source_digest,
                    "X-CortaLive-Revision":str(revision),"X-CortaLive-Part-Index":str(index),
                    "X-CortaLive-Part-Count":str(part_count),"X-CortaLive-Total-Size":str(total_size),
                    "X-CortaLive-Part-SHA256":part_hash}
                self._request("POST",base+"/parts/"+str(index),part,headers)
                sent+=len(part)
                if progress:progress(sent,total_size)
        if (path.stat().st_size,path.stat().st_mtime_ns)!=(before.st_size,before.st_mtime_ns):
            raise HybridTransportError("LOCAL_MEDIA_CHANGED",False)
        headers={"Content-Type":"application/json","Content-Length":"2",
            "X-CortaLive-Media-Consent":"yes","X-CortaLive-Source-Digest":source_digest,
            "X-CortaLive-Revision":str(revision),"X-CortaLive-Part-Count":str(part_count),
            "X-CortaLive-Total-Size":str(total_size),"X-CortaLive-Digest":media_hash,
            "X-CortaLive-Metadata":encoded}
        return self._request("POST",base+"/complete",b"{}",headers)

    def retry_candidate(self, clip_id, source_digest, revision):
        self._id(clip_id)
        if not re.fullmatch(r"[a-f0-9]{64}",str(source_digest or "")) or type(revision) is not int or revision<1:
            raise ValueError("Identidade de retry inválida")
        headers={"Content-Type":"application/json","Content-Length":"2",
                 "X-CortaLive-Media-Consent":"yes","X-CortaLive-Source-Digest":source_digest,
                 "X-CortaLive-Revision":str(revision)}
        try:return self._request("POST",f"/api/hybrid/candidates/{clip_id}/retry",b"{}",headers)
        except HybridTransportError as exc:
            if exc.code=="HTTP_404":return None
            raise

    def candidate_status(self, clip_id):
        self._id(clip_id)
        return self._request("GET", "/api/hybrid/candidates/" + clip_id)

    def delete_candidate(self, clip_id):
        self._id(clip_id)
        try:
            return self._request("POST", "/api/hybrid/candidates/" + clip_id + "/delete",
                                 b"{}", {"Content-Type": "application/json",
                                         "Content-Length": "2"})
        except HybridTransportError:
            # Only the authenticated hybrid delete route may acknowledge an absent id.
            # A generic 404 can mean that a proxy or older engine lacks this route.
            raise


def save_config(home, endpoint, token, enabled, media_consent):
    import os
    import tempfile
    import time
    from pathlib import Path
    if type(enabled) is not bool or type(media_consent) is not bool:
        raise ValueError("Preferências híbridas inválidas")
    if enabled and not media_consent:
        raise ValueError("Confirme o envio de mídia para análise VPS")
    if enabled or endpoint or token:
        HybridClient(endpoint, token)
    directory = Path(home)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink():
        raise ValueError("Diretório de configuração híbrida simbólico")
    os.chmod(directory,0o700)
    target = directory / "hybrid.json"
    if target.is_symlink():
        raise ValueError("Configuração híbrida simbólica não permitida")
    value = {"enabled": enabled, "media_consent": media_consent,
             "endpoint": str(endpoint).rstrip("/") if endpoint else "",
             "token": token if token else "", "updated": time.time()}
    raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
    fd, name = tempfile.mkstemp(prefix=".hybrid-", dir=directory)
    tmp = Path(name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
        os.chmod(target, 0o600)
    finally:
        tmp.unlink(missing_ok=True)
    return {"enabled": enabled, "media_consent": media_consent}


def load_config(home):
    import json
    from pathlib import Path
    path = Path(home) / "hybrid.json"
    if not path.exists() or path.is_symlink():
        return {"enabled": False, "media_consent": False}
    try:
        import stat
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            return {"enabled": False, "media_consent": False}
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError
        enabled = raw.get("enabled") is True
        consent = raw.get("media_consent") is True
        endpoint=str(raw.get("endpoint") or "")
        token=str(raw.get("token") or "")
        if not endpoint or not token:
            return {"enabled": False, "media_consent": False}
        HybridClient(endpoint, token)
        active=enabled and consent
        return {"enabled": active, "media_consent": active,
                "endpoint": endpoint, "token": token}
    except (OSError, ValueError, TypeError, KeyError):
        return {"enabled": False, "media_consent": False}
