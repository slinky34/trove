import httpx
import pytest

from trove import ratelimit


class R:
    def __init__(self, host, headers=None):
        self.client, self.headers = type("C", (), {"host": host}), headers or {}


def test_only_a_private_proxy_is_believed():
    assert ratelimit.client_ip(R("8.8.8.8", {"cf-connecting-ip": "1.2.3.4"})) == "ip:8.8.8.8"
    assert ratelimit.client_ip(R("172.18.0.1", {"cf-connecting-ip": "1.2.3.4"})) == "ip:1.2.3.4"
    assert ratelimit.client_ip(R("172.18.0.1", {"x-forwarded-for": "9.9.9.9, 1.2.3.4"})) == "ip:1.2.3.4"
    assert ratelimit.client_ip(R("172.18.0.1", {"x-forwarded-for": "junk"})) == "ip:172.18.0.1"


async def _login(c, who, password, ip):
    return (await c.post("/api/v1/auth/login", json={"username": who, "password": password},
                         headers={"cf-connecting-ip": ip})).status_code


@pytest.mark.parametrize("who", ["alice", "ALICE"])
async def test_a_stranger_locks_only_themselves_out(client, who):
    await client.post("/api/v1/auth/register", json={"username": "alice", "password": "correct-horse-battery"})
    codes = [await _login(client, who, "wrong-password", "1.2.3.4") for _ in range(11)]
    assert codes == [401] * 10 + [429]
    assert await _login(client, "alice", "correct-horse-battery", "1.2.3.4") == 429
    assert await _login(client, "alice", "correct-horse-battery", "5.6.7.8") == 200


async def test_one_address_trying_many_names_is_stopped(client):
    codes = [await _login(client, f"user{i}", "wrong-password", "1.2.3.4") for i in range(31)]
    assert codes == [401] * 30 + [429]


def test_many_addresses_at_one_account_are_stopped():
    for i in range(ratelimit.MAX_PER_ACCOUNT):
        ratelimit.failed(*ratelimit.account_keys("user", "alice", R(f"8.8.{i // 250}.{i % 250}")))
    with pytest.raises(Exception, match="Too many"):
        ratelimit.check(*ratelimit.account_keys("user", "alice", R("9.9.9.9")))


def test_made_up_names_do_not_push_out_real_counts(monkeypatch):
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 100)
    real = ratelimit.account_keys("user", "alice", R("1.1.1.1"))
    for _ in range(10):
        ratelimit.failed(real[1])
    for i in range(500):
        ratelimit.failed(f"user:made-up-{i}@2.2.2.2")
    assert len(ratelimit._failures) <= 101
    with pytest.raises(Exception, match="Too many"):
        ratelimit.check(real[1])


async def test_https_and_hidden_api_pages(session):
    from trove.main import create_app

    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://trove.example") as c:
        r = await c.get("/api/v1/version?a=1", headers={"cf-ray": "x", "x-forwarded-proto": "http"})
        assert (r.status_code, r.headers["location"]) == (308, "https://trove.example/api/v1/version?a=1")
        r = await c.get("/api/v1/version", headers={"cf-ray": "x", "x-forwarded-proto": "https"})
        assert r.status_code == 200 and "max-age" in r.headers["strict-transport-security"]
        r = await c.get("/api/v1/version", headers={"x-forwarded-proto": "http"})  # the home network
        assert r.status_code == 200 and "strict-transport-security" not in r.headers
        r = await c.get("/openapi.json")
        assert "paths" not in r.text
