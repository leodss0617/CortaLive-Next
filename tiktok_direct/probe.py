"""Read-only sandbox diagnostic. Does not publish, modify or log secrets."""
import argparse
import getpass
import json
import urllib.request
import urllib.error

BASE = "https://open.tiktokapis.com/v2/post/publish/"
PATHS = {"creator": "creator_info/query/", "status": "status/fetch/"}

def request(action, token, publish_id=None):
    if action not in PATHS or not token.strip():
        raise ValueError("Ação ou token inválido")
    if action == "status" and not publish_id:
        raise ValueError("Informe publish_id")
    body = {"publish_id": publish_id} if action == "status" else {}
    req = urllib.request.Request(BASE + PATHS[action], data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json; charset=UTF-8"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.load(response)
    except urllib.error.HTTPError as e:
        try:
            code = json.load(e).get("error", {}).get("code", "unknown")
        except (ValueError, AttributeError):
            code = "unknown"
        raise RuntimeError(f"HTTP {e.code}: {code}") from None
    code = result.get("error", {}).get("code")
    if code != "ok":
        raise RuntimeError(f"TikTok: {code}")
    return result.get("data", {})

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=PATHS)
    p.add_argument("publish_id", nargs="?")
    a = p.parse_args()
    token = getpass.getpass("Access token Sandbox (não é client secret): ")
    try:
        print(json.dumps(request(a.action, token, a.publish_id), ensure_ascii=False, indent=2))
    except (ValueError, RuntimeError, urllib.error.URLError) as e:
        p.exit(1, f"Consulta não concluída: {e}\n")

if __name__ == "__main__":
    main()
