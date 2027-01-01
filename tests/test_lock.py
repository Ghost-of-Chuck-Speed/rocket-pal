import pytest


@pytest.mark.asyncio
async def test_acquire_success(mock_redis):
    from app.lock import acquire
    mock_redis.set.return_value = True
    assert await acquire("user-001") is True


@pytest.mark.asyncio
async def test_acquire_already_held(mock_redis):
    from app.lock import acquire
    mock_redis.set.return_value = None  # Redis returns None when NX fails
    assert await acquire("user-001") is False


@pytest.mark.asyncio
async def test_release(mock_redis):
    from app.lock import release
    await release("user-001")
    mock_redis.delete.assert_called_once_with("lock:rocketpal:user-001")
