import json

import pytest

from app.models import HistoryMessage


@pytest.mark.asyncio
async def test_get_empty(mock_redis):
    from app.history import get

    mock_redis.get.return_value = None
    result = await get("user-001", "chan-001")
    assert result == []
    mock_redis.get.assert_awaited_once_with("history:rocketpal:chan-001:user-001")


@pytest.mark.asyncio
async def test_history_is_scoped_by_channel(mock_redis):
    from app.history import get

    mock_redis.get.return_value = None
    await get("user-001", "chan-001")
    await get("user-001", "chan-002")

    assert mock_redis.get.await_args_list[0].args == (
        "history:rocketpal:chan-001:user-001",
    )
    assert mock_redis.get.await_args_list[1].args == (
        "history:rocketpal:chan-002:user-001",
    )


@pytest.mark.asyncio
async def test_append_and_cap(mock_redis):
    from app import history

    existing = []
    for i in range(10):
        existing.append({"role": "user", "content": f"q{i}"})
        existing.append({"role": "assistant", "content": f"a{i}"})

    mock_redis.get.return_value = json.dumps(existing)
    await history.append("user-001", "new question", "new answer", "chan-001")

    written = json.loads(mock_redis.set.call_args[0][1])
    assert len(written) == 20
    assert written[0]["content"] == "q1"
    assert written[-1]["content"] == "new answer"
    assert mock_redis.set.call_args[0][0] == "history:rocketpal:chan-001:user-001"


@pytest.mark.asyncio
async def test_corrupt_history_returns_empty(mock_redis):
    from app.history import get

    mock_redis.get.return_value = "not-json{"
    result = await get("user-001", "chan-001")
    assert result == []