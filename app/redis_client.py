import redis.asyncio as aioredis

from app.config import settings

_pool: aioredis.Redis[str] | None = None


def get_redis() -> aioredis.Redis[str]:
    global _pool
    if _pool is None:
        _pool = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _pool
