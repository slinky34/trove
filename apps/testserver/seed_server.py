"""First-run setup of the throwaway server. Refuses anything but 127.0.0.1:11999."""
import httpx, time, json
B="http://127.0.0.1:11999/api/v1"; P=(__import__("os").environ.get("TROVE_TEST_HOME") or __import__("os").path.dirname(__import__("os").path.abspath(__file__)))+"/media/"
c=httpx.Client(base_url=B,timeout=20,trust_env=False)
r=c.post("/auth/register",json={"username":"tester","password":"throwaway-pass-1"})
if r.status_code>=400: r=c.post("/auth/login",json={"username":"tester","password":"throwaway-pass-1"})
r.raise_for_status(); c.headers["Authorization"]="Bearer "+r.json()["access_token"]
have={l["name"] for l in c.get("/libraries").json()}
for n,p,t in [("Books","books","book"),("Audiobooks","audiobooks","audiobook"),("Manga","comics","comic")]:
    if n not in have:
        x=c.post("/libraries",json={"name":n,"path":P+p,"media_type":t,"fetch_metadata":False}); print(n,x.status_code,x.text[:120])
for _ in range(40):
    L=c.get("/libraries").json()
    if all(l["item_count"] and not l["scanning"] for l in L): break
    time.sleep(.5)
print([(l["name"],l["item_count"]) for l in L])
for it in c.get("/items",params={"limit":50}).json()["items"]: print(it["id"],it["media_type"],it["title"],it["series_id"],it["formats"],it["has_cover"])
s=c.get("/series").json(); print(json.dumps(s["items"][:1])); print(json.dumps(c.get(f"/series/{s['items'][0]['id']}").json())[:1800])
a=[i for i in c.get("/items",params={"media_type":"audiobook"}).json()["items"]]
for i in a: print(json.dumps(c.get(f"/items/{i['id']}/audio").json()))
print(json.dumps(c.get("/requests/capabilities").json())); print(c.get("/me/permissions").json())
