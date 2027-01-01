"""Per-user conversation history stored in Redis as a JSON list.

Keeps at most `settings.history_max_pairs` user+assistant pairs (2× messages).
Oldest pairs are evicted when the cap is hit.  The 24-h TTL is refreshed on
every write so active conversations don't expire mid-day.
"""
import json
import logging
from app.config import settings
from app.models import HistoryMessage
from app.redis_client import get_redis

logger = logging.getLogger(__name__)

_KEY_PREFIX = "history:rocketpal:"


def _key(user_id: str) -> str:
    return f"{_KEY_PREFIX}{user_id}"


async def get(user_id: str) -> list[HistoryMessage]:
    r = get_redis()
    raw = await r.get(_key(user_id))
    if not raw:
        return []
    try:
        return [HistoryMessage(**m) for m in json.loads(raw)]
    except Exception:
        logger.exception("Failed to parse history for %s — resetting", user_id)
        return []


async def append(user_id: str, user_text: str, assistant_text: str) -> None:
    """Append a completed exchange and evict oldest pairs beyond the cap."""
    messages = await get(user_id)
    messages.append(HistoryMessage(role="user", content=user_text))
    messages.append(HistoryMessage(role="assistant", content=assistant_text))

    max_messages = settings.history_max_pairs * 2
    if len(messages) > max_messages:
        # Drop oldest pair (2 messages) to stay within cap
        messages = messages[len(messages) - max_messages :]

    r = get_redis()
    await r.set(
        _key(user_id),
        json.dumps([m.model_dump() for m in messages]),
        ex=settings.history_ttl_seconds,
    )


async def clear(user_id: str) -> None:
    r = get_redis()
    await r.delete(_key(user_id))
