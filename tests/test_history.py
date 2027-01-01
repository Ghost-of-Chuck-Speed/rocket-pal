import json
import pytest
from app.models import HistoryMessage


@pytest.mark.asyncio
async def test_get_empty(mock_redis):
    from app.history import get
    mock_redis.get.return_value = None
    result = await get("user-001")
    assert result == []


@pytest.mark.asyncio
async def test_append_and_cap(mock_redis):
    from app import history

    # Seed with max_pairs worth of history already
    existing = []
    for i in range(10):  # 10 pairs = 20 messages (default cap)
        existing.append({"role": "user", "content": f"q{i}"})
        existing.append({"role": "assistant", "content": f"a{i}"})

    mock_redis.get.return_value = json.dumps(existing)
    await history.append("user-001", "new question", "new answer")

    written = json.loads(mock_redis.set.call_args[0][1])
    assert len(written) == 20  # still capped at 20 (10 pairs)
    # Oldest pair should have been evicted — first message is now q1, not q0
    assert written[0]["content"] == "q1"
    assert written[-1]["content"] == "new answer"


@pytest.mark.asyncio
async def test_corrupt_history_returns_empty(mock_redis):
    from app.history import get
    mock_redis.get.return_value = "not-json{"
    result = await get("user-001")
    assert result == []
