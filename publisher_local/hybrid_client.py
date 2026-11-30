"""Authenticated HTTPS client for the Termux-to-VPS hybrid contract."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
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

    def _request(self, method, path, body=None, headers=None):
        request_headers = {"Authorization": "Bearer " + self.token,
                           "X-CortaLive-Hybrid-Protocol": "1",
                           "Accept": "application/json"}
        request_headers.update(headers or {})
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

    def upload_candidate(self, clip_id, source_digest, revision, media_path, metadata):
        self._id(clip_id)
        if not re.fullmatch(r"[a-f0-9]{64}", str(source_digest or "")):
            raise ValueError("Hash de origem inválido")
        if type(revision) is not int or revision < 1:
            raise ValueError("Revisão inválida")
        if not isinstance(metadata, dict) or metadata.get("media_consent") is not True:
            raise ValueError("Consentimento explícito de mídia necessário")
        path = Path(media_path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > self.MAX_BYTES:
            raise ValueError("Proxy indisponível ou fora do limite")
        media = path.read_bytes()
        media_digest = hashlib.sha256(media).hexdigest()
        payload = {key: metadata[key] for key in
                   ("title", "source_name", "score", "duration", "transcript",
                    "source_job_id", "sequence_start", "sequence_connection")
                   if key in metadata}
        payload["source_digest"] = source_digest
        encoded = base64.urlsafe_b64encode(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode("ascii").rstrip("=")
        return self._request("POST", "/api/hybrid/candidates/" + clip_id, media, {
            "Content-Type": "video/mp4",
            "Content-Length": str(len(media)),
            "X-CortaLive-Media-Consent": "yes",
            "X-CortaLive-Digest": media_digest,
            "X-CortaLive-Source-Digest": source_digest,
            "X-CortaLive-Revision": str(revision),
            "X-CortaLive-Metadata": encoded,
        })

    def candidate_status(self, clip_id):
        self._id(clip_id)
        return self._request("GET", "/api/hybrid/candidates/" + clip_id)

    def delete_candidate(self, clip_id):
        self._id(clip_id)
        return self._request("POST", "/api/hybrid/candidates/" + clip_id + "/delete",
                             b"{}", {"Content-Type": "application/json",
                                     "Content-Length": "2"})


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
