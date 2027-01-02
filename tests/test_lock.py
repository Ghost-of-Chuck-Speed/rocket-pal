from unittest.mock import AsyncMock, patch

import pytest

from app import lock


@pytest.mark.asyncio
async def test_acquire_success(mock_redis):
    mock_redis.set.return_value = True
    token = await lock.acquire("user-001")

    assert isinstance(token, str)
    assert token
    args = mock_redis.set.await_args
    assert args.args == ("lock:rocketpal:user-001", token)
    assert args.kwargs == {"nx": True, "ex": lock._LOCK_TTL}


@pytest.mark.asyncio
async def test_acquire_already_held(mock_redis):
    mock_redis.set.return_value = None
    assert await lock.acquire("user-001") is None


@pytest.mark.asyncio
async def test_release_only_when_owned(mock_redis):
    mock_redis.eval.return_value = 1
    assert await lock.release("user-001", "token") is True
    mock_redis.eval.assert_awaited_once_with(
        lock._RELEASE_SCRIPT,
        1,
        "lock:rocketpal:user-001",
        "token",
    )


@pytest.mark.asyncio
async def test_release_does_not_delete_another_owners_lock(mock_redis):
    mock_redis.eval.return_value = 0
    assert await lock.release("user-001", "stale-token") is False


@pytest.mark.asyncio
async def test_renew_only_when_owned(mock_redis):
    mock_redis.eval.return_value = 1
    assert await lock.renew("user-001", "token") is True
    mock_redis.eval.assert_awaited_once_with(
        lock._RENEW_SCRIPT,
        1,
        "lock:rocketpal:user-001",
        "token",
        lock._LOCK_TTL,
    )


@pytest.mark.asyncio
async def test_renew_loop_stops_when_ownership_is_lost():
    with (
        patch("app.lock.asyncio.sleep", new=AsyncMock()),
        patch("app.lock.renew", new=AsyncMock(return_value=False)),
    ):
        await lock._renew_loop("user-001", "token")


@pytest.mark.asyncio
async def test_hold_yields_false_when_lock_is_unavailable():
    with (
        patch("app.lock.acquire", new=AsyncMock(return_value=None)),
        patch("app.lock.release", new=AsyncMock()) as mock_release,
    ):
        async with lock.hold("user-001") as acquired:
            assert acquired is False

    mock_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_hold_releases_with_ownership_token():
    with (
        patch("app.lock.acquire", new=AsyncMock(return_value="token")),
        patch("app.lock.release", new=AsyncMock(return_value=True)) as mock_release,
    ):
        async with lock.hold("user-001") as acquired:
            assert acquired is True

    mock_release.assert_awaited_once_with("user-001", "token")