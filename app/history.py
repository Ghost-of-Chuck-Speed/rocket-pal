"""Per-user, per-channel conversation history stored in Redis as a JSON list.

Keeps at most `settings.history_max_pairs` user+assistant pairs (2× messages).
Oldest pairs are evicted when the cap is hit. The TTL is refreshed on every write
so active conversations don't expire mid-day.
"""
import json
import logging

from app.config import settings
from app.models import HistoryMessage
from app.redis_client import get_redis

logger = logging.getLogger(__name__)

_KEY_PREFIX = "history:rocketpal:"


def _key(user_id: str, channel_id: str) -> str:
    return f"{_KEY_PREFIX}{channel_id}:{user_id}"


async def get(user_id: str, channel_id: str) -> list[HistoryMessage]:
    r = get_redis()
    raw = await r.get(_key(user_id, channel_id))
    if not raw:
        return []
    try:
        return [HistoryMessage(**message) for message in json.loads(raw)]
    except Exception:
        logger.exception(
            "Failed to parse history for user %s in channel %s — resetting",
            user_id,
            channel_id,
        )
        return []


async def append(
    user_id: str,
    user_text: str,
    assistant_text: str,
    channel_id: str,
) -> None:
    """Append a completed exchange and evict oldest pairs beyond the cap."""
    messages = await get(user_id, channel_id)
    messages.append(HistoryMessage(role="user", content=user_text))
    messages.append(HistoryMessage(role="assistant", content=assistant_text))

    max_messages = settings.history_max_pairs * 2
    if len(messages) > max_messages:
        messages = messages[len(messages) - max_messages :]

    r = get_redis()
    await r.set(
        _key(user_id, channel_id),
        json.dumps([message.model_dump() for message in messages]),
        ex=settings.history_ttl_seconds,
    )


async def clear(user_id: str, channel_id: str) -> None:
    r = get_redis()
    await r.delete(_key(user_id, channel_id))