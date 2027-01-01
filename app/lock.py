"""Per-user Redis lock — ensures at most one in-flight request per user."""
import logging
from app.redis_client import get_redis

logger = logging.getLogger(__name__)

_LOCK_TTL = 600  # 10 min — safety expiry; agent loop can run up to ~10 × 120 s
_KEY_PREFIX = "lock:rocketpal:"


def _key(user_id: str) -> str:
    return f"{_KEY_PREFIX}{user_id}"


async def acquire(user_id: str) -> bool:
    """Returns True if the lock was acquired, False if already held."""
    r = get_redis()
    acquired = await r.set(_key(user_id), "1", nx=True, ex=_LOCK_TTL)
    return bool(acquired)


async def release(user_id: str) -> None:
    r = get_redis()
    await r.delete(_key(user_id))
