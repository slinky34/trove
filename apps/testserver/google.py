"""A stand-in for Google on 127.0.0.1:11996: consent, tokens, and a Drive that is a folder on disk.

The Drive is $TROVE_TEST_HOME/drive (made if missing). Add, change or remove files there to
see watching work. Accounts, tokens and files are all made up.
"""
import base64
import hashlib
import html
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

HOME = Path(os.environ.get("TROVE_TEST_HOME") or Path(__file__).parent).resolve() / "drive"
FOLDER = "application/vnd.google-apps.folder"
codes: dict[str, str] = {}


def fid(path: Path) -> str:
    rel = path.relative_to(HOME).as_posix()
    return "root" if rel == "." else base64.urlsafe_b64encode(rel.encode()).decode().rstrip("=")


def at(i: str) -> Path:
    rel = "." if i == "root" else base64.urlsafe_b64decode(i + "=" * (-len(i) % 4)).decode()
    path = (HOME / rel).resolve()
    if path != HOME and HOME not in path.parents:
        raise ValueError(i)
    return path


def meta(path: Path) -> dict:
    out = {"id": fid(path), "name": path.name, "mimeType": FOLDER if path.is_dir() else "application/octet-stream"}
    if path.is_file():
        data = path.read_bytes()
        out |= {"md5Checksum": hashlib.md5(data).hexdigest(), "size": str(len(data))}
    return out


class Google(BaseHTTPRequestHandler):
    def send(self, body, status=200, kind="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if kind == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/auth":
            code = hashlib.sha256(q["state"].encode()).hexdigest()
            codes[code] = q["code_challenge"]
            back = f"{q['redirect_uri']}?state={quote(q['state'])}"
            return self.send(
                "<meta name=viewport content='width=device-width'><body style='font:20px sans-serif;padding:30px'>"
                "<h2>Pretend Google</h2><p>Trove wants to see your Drive files.</p>"
                f"<p><a href='{html.escape(back)}&code={code}'>Allow</a></p>"
                f"<p><a href='{html.escape(back)}&error=access_denied'>Cancel</a></p>", kind="text/html")
        if self.headers.get("Authorization") != "Bearer pretend-access":
            return self.send({"error": {"message": "Invalid Credentials"}}, 401)
        if url.path == "/drive/about":
            return self.send({"user": {"emailAddress": "someone@example.com"}})
        if url.path == "/drive/files":
            m = re.match(r"'([^']+)' in parents", q["q"])
            rows = [meta(p) for p in sorted(at(m.group(1)).iterdir()) if not p.name.startswith(".")] if m else []
            if FOLDER in q["q"]:
                rows = [r for r in rows if r["mimeType"] == FOLDER]
            return self.send({"files": rows})
        path = at(unquote(url.path.rsplit("/", 1)[1]))
        if not path.exists():
            return self.send({"error": {"message": "File not found"}}, 404)
        if q.get("alt") == "media":
            return self.send(path.read_bytes(), kind="application/octet-stream")
        return self.send(meta(path))

    def do_POST(self):  # noqa: N802
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
        if self.path == "/revoke":
            return self.send({})
        if form["grant_type"] == "authorization_code":
            made = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
            if codes.pop(form["code"], None) != made:
                return self.send({"error": "invalid_grant"}, 400)
        self.send({"access_token": "pretend-access", "refresh_token": "pretend-refresh", "expires_in": 3600})


HOME.mkdir(parents=True, exist_ok=True)
ThreadingHTTPServer(("127.0.0.1", 11996), Google).serve_forever()
