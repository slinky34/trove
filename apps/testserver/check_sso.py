"""Signs in the way the apps do, through the pretend provider: python3 check_sso.py"""
import base64, hashlib, http.cookiejar, json, urllib.error, urllib.request
S = "http://127.0.0.1:11999/api/v1/auth/oidc"; b64 = lambda x: base64.urlsafe_b64encode(x).rstrip(b"=").decode()
V = "A" * 43; C = b64(hashlib.sha256(V.encode()).digest()); end = ""
class Stop(urllib.request.HTTPRedirectHandler):
    def http_error_302(self, req, fp, code, msg, h):
        global end
        if h["Location"].startswith("trove:"): end = h["Location"]; return fp
        return super().http_error_302(req, fp, code, msg, h)
def code():
    urllib.request.build_opener(Stop, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open(f"{S}/login?app_challenge={C}", timeout=20); return end.split("code=")[1]
def exchange(**k):
    try: r = urllib.request.urlopen(urllib.request.Request(S + "/exchange", json.dumps(k).encode(), {"content-type": "application/json"})); return r.status, bool(json.load(r)["access_token"])
    except urllib.error.HTTPError as e: return e.code, False
assert exchange(code=code(), verifier=V) == (200, True); assert exchange(code=code()) == (400, False); assert exchange(code=code(), verifier="B" * 43) == (400, False)
print("sso ok: the right app gets in, a stolen code doesn't")
