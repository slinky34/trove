"""Single sign-on settings saved from the web page."""

from __future__ import annotations

from tests.test_media_hub import _auth, _register, _sso_login, oidc_provider  # noqa: F401


async def test_admin_saves_oidc_from_web(client, settings):
    admin = await _register(client)
    assert (await client.get("/api/v1/auth/oidc/config")).json()["enabled"] is False
    body = {"oidc_provider": "latchkey", "oidc_issuer": "http://192.168.0.107:9091/", "oidc_client_id": "trove",
            "oidc_client_secret": "shh-secret", "oidc_name": "Latchkey", "oidc_admin_group": "admins"}
    r = await client.put("/api/v1/auth/oidc/settings", json=body, headers=_auth(admin))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["enabled"] is True
    assert out["values"]["oidc_issuer"] == "http://192.168.0.107:9091"  # trailing slash trimmed
    assert out["values"]["oidc_client_secret"] is True and "shh-secret" not in r.text
    assert out["source"]["oidc_issuer"] == "saved"
    assert settings.oidc_client_secret == "shh-secret"
    cfg = (await client.get("/api/v1/auth/oidc/config")).json()
    assert cfg == {"enabled": True, "name": "Latchkey", "only": False, "app": True}

    # A blank secret keeps the stored one; None returns a key to the environment's value.
    r = await client.put("/api/v1/auth/oidc/settings", json={"oidc_client_secret": "", "oidc_name": None},
                         headers=_auth(admin))
    assert settings.oidc_client_secret == "shh-secret"
    assert r.json()["values"]["oidc_name"] == "SSO"

    # Clearing the secret switches the button off.
    r = await client.put("/api/v1/auth/oidc/settings", json={"oidc_client_secret": False}, headers=_auth(admin))
    assert r.json()["enabled"] is False


async def test_sso_settings_validation_and_access(client, settings, monkeypatch):
    admin = await _register(client)
    monkeypatch.setattr(settings, "open_registration", True)
    user = await _register(client, "bob")
    assert (await client.get("/api/v1/auth/oidc/settings", headers=_auth(user))).status_code == 403
    assert (await client.put("/api/v1/auth/oidc/settings", json={"oidc_only": True},
                             headers=_auth(user))).status_code == 403
    bad = [{"oidc_issuer": "idp.example.com"}, {"auth_proxy_trusted": "0.0.0.0/0"},
           {"auth_proxy_trusted": "not-an-ip"}, {"auth_proxy_header": "Remote User"}]
    for patch in bad:
        r = await client.put("/api/v1/auth/oidc/settings", json=patch, headers=_auth(admin))
        assert r.status_code == 400, patch
    r = await client.put("/api/v1/auth/oidc/settings", json={"auth_proxy_header": "Remote-User",
                         "auth_proxy_trusted": "172.18.0.0/16,192.168.0.107", "oidc_scopes": "profile email"},
                         headers=_auth(admin))
    assert r.status_code == 200
    assert settings.auth_proxy_trusted == "172.18.0.0/16, 192.168.0.107"
    assert settings.oidc_scopes == "openid profile email"
    assert (await client.get("/api/v1/auth/status")).json()["proxy_auth"] is True


async def test_saved_settings_sign_in_and_test_button(client, session, settings, oidc_provider):  # noqa: F811
    admin = await _register(client)
    # The fixture's values count as the environment's; saving the same client from the web still signs in.
    r = await client.put("/api/v1/auth/oidc/settings", json={"oidc_client_id": "trove", "oidc_client_secret": "s3cret"},
                         headers=_auth(admin))
    assert r.json()["source"]["oidc_issuer"] == "env" and r.json()["source"]["oidc_client_id"] == "saved"
    r = await _sso_login(client, oidc_provider)
    assert r.status_code == 302 and "sso=" in r.headers["location"], r.headers["location"]

    t = (await client.post("/api/v1/auth/oidc/test", json={"issuer": "https://idp.test/"}, headers=_auth(admin))).json()
    assert t["ok"] is True, t
    t = (await client.post("/api/v1/auth/oidc/test", json={"issuer": "https://idp.test/other"},
                           headers=_auth(admin))).json()
    assert t["ok"] is False
