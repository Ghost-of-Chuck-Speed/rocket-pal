import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest

from app.main import _handle, _valid_webhook_token
from app.models import RocketChatWebhook


@asynccontextmanager
async def _acquired_lock(user_id: str):
    yield True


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


def test_webhook_token_uses_constant_time_compare_and_handles_unicode():
    assert _valid_webhook_token("webhook-secret") is True
    assert _valid_webhook_token("webhook-secret-extra") is False
    assert _valid_webhook_token("sëcret") is False


@pytest.mark.asyncio
async def test_handle_uses_channel_scoped_history(rc_webhook_payload):
    payload = RocketChatWebhook(**rc_webhook_payload)

    with (
        patch("app.main.lock.hold", new=_acquired_lock),
        patch("app.main.history.get", new=AsyncMock(return_value=[])) as mock_get,
        patch("app.main.runner.run", new=AsyncMock(return_value="answer")) as mock_run,
        patch("app.main.post_message", new=AsyncMock()) as mock_post,
        patch("app.main.history.append", new=AsyncMock()) as mock_append,
    ):
        await _handle(payload)

    mock_get.assert_awaited_once_with("user-001", "chan-001")
    mock_run.assert_awaited_once_with("hello bot", [])
    mock_post.assert_awaited_once_with("chan-001", "answer")
    mock_append.assert_awaited_once_with(
        "user-001", "hello bot", "answer", "chan-001"
    )


@pytest.mark.asyncio
async def test_handle_replaces_empty_model_response(rc_webhook_payload):
    payload = RocketChatWebhook(**rc_webhook_payload)

    with (
        patch("app.main.lock.hold", new=_acquired_lock),
        patch("app.main.history.get", new=AsyncMock(return_value=[])),
        patch("app.main.runner.run", new=AsyncMock(return_value="")),
        patch("app.main.post_message", new=AsyncMock()) as mock_post,
        patch("app.main.history.append", new=AsyncMock()),
    ):
        await _handle(payload)

    assert "empty response" in mock_post.await_args.args[1]


@pytest.mark.asyncio
async def test_handle_times_out_long_running_agent(rc_webhook_payload):
    payload = RocketChatWebhook(**rc_webhook_payload)
    cancelled = asyncio.Event()

    async def slow_run(user_text, history):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "late answer"

    with (
        patch("app.main.lock.hold", new=_acquired_lock),
        patch("app.main.history.get", new=AsyncMock(return_value=[])),
        patch("app.main.runner.run", new=slow_run),
        patch("app.main.settings.agent_total_timeout_seconds", 0.01),
        patch("app.main.post_message", new=AsyncMock()) as mock_post,
        patch("app.main.history.append", new=AsyncMock()) as mock_append,
    ):
        await _handle(payload)

    assert cancelled.is_set()
    assert "took too long" in mock_post.await_args.args[1]
    mock_append.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_times_out_history_retrieval(rc_webhook_payload):
    payload = RocketChatWebhook(**rc_webhook_payload)
    cancelled = asyncio.Event()

    async def slow_get(user_id, channel_id):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return []

    with (
        patch("app.main.lock.hold", new=_acquired_lock),
        patch("app.main.history.get", new=slow_get),
        patch("app.main.runner.run", new=AsyncMock(return_value="answer")) as mock_run,
        patch("app.main.settings.agent_total_timeout_seconds", 0.01),
        patch("app.main.post_message", new=AsyncMock()) as mock_post,
        patch("app.main.history.append", new=AsyncMock()) as mock_append,
    ):
        await _handle(payload)

    assert cancelled.is_set()
    assert "took too long" in mock_post.await_args.args[1]
    mock_run.assert_not_awaited()
    mock_append.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_does_not_append_history_when_delivery_fails(rc_webhook_payload):
    payload = RocketChatWebhook(**rc_webhook_payload)

    with (
        patch("app.main.lock.hold", new=_acquired_lock),
        patch("app.main.history.get", new=AsyncMock(return_value=[])),
        patch("app.main.runner.run", new=AsyncMock(return_value="answer")),
        patch(
            "app.main.post_message",
            new=AsyncMock(side_effect=RuntimeError("delivery failed")),
        ),
        patch("app.main.history.append", new=AsyncMock()) as mock_append,
    ):
        await _handle(payload)

    mock_append.assert_not_awaited()