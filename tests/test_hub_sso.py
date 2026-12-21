"""Dang nhap chung: token RS256 cua Hub Auth duoc chap nhan, tao tai khoan hub-<id>, khong the mao danh admin."""
from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

import security
from hub_auth_client import HubVerifier


@pytest.fixture()
def hub_token(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    v = HubVerifier("http://hub/jwks", "http://hub")
    v._keys = {"k1": key.public_key()}
    v._fetched = time.time()
    monkeypatch.setattr(security, "_hub", v)

    def make(sub="77", username="admin", iss="http://hub", exp=3600, role=None):
        now = int(time.time())
        claims = {"iss": iss, "sub": sub, "username": username, "iat": now, "exp": now + exp}
        if role:
            claims["role"] = role
        return jwt.encode(claims, key,
                          algorithm="RS256", headers={"kid": "k1"})
    return make


def test_hub_token_is_accepted_and_maps_to_local_account(client, hub_token):
    h = {"Authorization": f"Bearer {hub_token()}"}
    me = client.get("/db/auth/me", headers=h)
    assert me.status_code == 200 and me.json()["username"] == "hub-77"
    again = client.get("/db/auth/me", headers=h).json()
    assert again["id"] == me.json()["id"]  # lan hai khong tao tai khoan moi


def test_hub_user_named_admin_cannot_open_sql_page(client, hub_token):
    h = {"Authorization": f"Bearer {hub_token(sub='5', username='admin')}"}
    assert client.get("/db/auth/me", headers=h).json()["username"] == "hub-5"
    res = client.get("/db/sql/tables", headers=h)
    assert res.status_code in (403, 404)


def test_bad_hub_tokens_are_rejected(client, hub_token):
    evil = {"Authorization": f"Bearer {hub_token(iss='http://evil')}"}
    assert client.get("/db/auth/me", headers=evil).status_code == 401
    assert client.get("/db/auth/me", headers={"Authorization": f"Bearer {hub_token(exp=-5)}"}).status_code == 401


def test_cannot_register_reserved_hub_prefix(client):
    assert client.post("/db/auth/register", json={"username": "hub-1", "password": "secret123"}).status_code == 409


def test_train_needs_admin_role_not_a_username(client, hub_token):
    assert client.post("/models/train", headers={"Authorization": f"Bearer {hub_token(username='admin')}"}).status_code == 403
    assert client.post("/models/train", headers={"Authorization": f"Bearer {hub_token(role='user')}"}).status_code == 403
    assert security.require_admin({"role": "admin"}) == {"role": "admin"}
