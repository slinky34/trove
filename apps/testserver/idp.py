"""A pretend sign-on provider on 127.0.0.1:11998 that lets everyone in as "reader". Testing only."""
import base64, hashlib, json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
ME = "http://127.0.0.1:11998"; asked = {}
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
class H(BaseHTTPRequestHandler):
    def send(self, body, code=200, **headers):
        self.send_response(code); [self.send_header(k, v) for k, v in headers.items()]; self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path.endswith("openid-configuration"): return self.send(json.dumps({"issuer": ME, "authorization_endpoint": ME + "/authorize", "token_endpoint": ME + "/token"}))
        if u.path == "/authorize":
            code = b64(hashlib.sha256(self.path.encode()).digest()); asked[code] = q
            return self.send("", 302, Location=q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]}))
        self.send("", 404)
    def do_POST(self):
        f = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}; q = asked.pop(f.get("code"), None)
        if not q or b64(hashlib.sha256(f["code_verifier"].encode()).digest()) != q["code_challenge"]: return self.send("{}", 400)
        claims = {"iss": ME, "aud": q["client_id"], "sub": "1", "nonce": q["nonce"], "exp": int(time.time()) + 300, "preferred_username": "reader", "name": "Reader"}
        self.send(json.dumps({"id_token": ".".join([b64(b'{"alg":"HS256","typ":"JWT"}'), b64(json.dumps(claims).encode()), b64(b"x")]), "access_token": "x"}))
ThreadingHTTPServer(("127.0.0.1", 11998), H).serve_forever()
