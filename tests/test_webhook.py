import pytest
from unittest.mock import AsyncMock, patch


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_webhook_bad_token(client, rc_webhook_payload):
    rc_webhook_payload["token"] = "wrong"
    resp = client.post("/webhook", json=rc_webhook_payload)
    assert resp.status_code == 401


def test_webhook_wrong_channel(client, rc_webhook_payload):
    rc_webhook_payload["channel_id"] = "other-channel"
    resp = client.post("/webhook", json=rc_webhook_payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_webhook_unlisted_user(client, rc_webhook_payload):
    rc_webhook_payload["user_name"] = "attacker"
    resp = client.post("/webhook", json=rc_webhook_payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_webhook_bot_message_ignored(client, rc_webhook_payload):
    rc_webhook_payload["bot"] = True
    resp = client.post("/webhook", json=rc_webhook_payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_webhook_queued(client, rc_webhook_payload):
    with patch("app.main._handle", new_callable=AsyncMock):
        resp = client.post("/webhook", json=rc_webhook_payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "queued"
