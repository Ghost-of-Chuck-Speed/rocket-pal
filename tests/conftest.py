import pytest
from unittest.mock import AsyncMock, MagicMock
from fastapi.testclient import TestClient

# Minimal env so Settings doesn't fail on import during tests
import os
os.environ.setdefault("ROCKETCHAT_BOT_TOKEN", "test-token")
os.environ.setdefault("ROCKETCHAT_BOT_USER_ID", "bot-uid")
os.environ.setdefault("ROCKETCHAT_WEBHOOK_TOKEN", "webhook-secret")
os.environ.setdefault("ALLOWED_CHANNEL_ID", "chan-001")
os.environ.setdefault("ALLOWED_USERNAMES", "testuser")


@pytest.fixture
def rc_webhook_payload() -> dict:
    return {
        "token": "webhook-secret",
        "channel_id": "chan-001",
        "channel_name": "rocket-pal",
        "ts": "2026-01-01T00:00:00Z",
        "user_id": "user-001",
        "user_name": "testuser",
        "text": "hello bot",
        "bot": False,
    }


@pytest.fixture
def mock_redis(mocker):
    r = AsyncMock()
    r.set = AsyncMock(return_value=True)
    r.get = AsyncMock(return_value=None)
    r.delete = AsyncMock(return_value=1)
    mocker.patch("app.redis_client.get_redis", return_value=r)
    mocker.patch("app.history.get_redis", return_value=r)
    mocker.patch("app.lock.get_redis", return_value=r)
    return r


@pytest.fixture
def client(mock_redis):
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)
