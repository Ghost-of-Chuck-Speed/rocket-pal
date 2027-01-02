"""Per-user Redis lock with ownership tokens and automatic renewal.

The token prevents one request from releasing a lock that has since been
acquired by another request. A background heartbeat keeps long agent runs from
losing the lock when they exceed the key's safety TTL.
"""
import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager, suppress
from typing import Protocol, cast

from app.redis_client import get_redis

logger = logging.getLogger(__name__)

_LOCK_TTL = 300
_RENEW_INTERVAL = 100
_KEY_PREFIX = "lock:rocketpal:"

_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""
_RENEW_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('expire', KEYS[1], ARGV[2])
end
return 0
"""


class _LockRedis(Protocol):
    """Typed subset of the Redis client used for lock scripts."""

    def eval(
        self,
        script: str,
        numkeys: int,
        *keys_and_args: str | int,
    ) -> Awaitable[object]: ...


def _key(user_id: str) -> str:
    return f"{_KEY_PREFIX}{user_id}"


async def acquire(user_id: str) -> str | None:
    """Acquire the user's lock and return its ownership token, or None if held."""
    token = uuid.uuid4().hex
    acquired = await get_redis().set(_key(user_id), token, nx=True, ex=_LOCK_TTL)
    return token if acquired else None


async def release(user_id: str, token: str) -> bool:
    """Release the lock only if *token* still owns it."""
    redis = cast(_LockRedis, get_redis())
    released = await redis.eval(_RELEASE_SCRIPT, 1, _key(user_id), token)
    return bool(released)


async def renew(user_id: str, token: str) -> bool:
    """Extend the lock TTL only if *token* still owns it."""
    redis = cast(_LockRedis, get_redis())
    renewed = await redis.eval(_RENEW_SCRIPT, 1, _key(user_id), token, _LOCK_TTL)
    return bool(renewed)


async def _renew_loop(user_id: str, token: str) -> None:
    while True:
        try:
            await asyncio.sleep(_RENEW_INTERVAL)
            if not await renew(user_id, token):
                logger.warning("Lost lock ownership while processing user %s", user_id)
                return
        except asyncio.CancelledError:
            raise
        except Exception:
            # Keep the request alive; a later renewal may recover before expiry.
            logger.exception("Failed to renew lock for user %s", user_id)


@asynccontextmanager
async def hold(user_id: str) -> AsyncIterator[bool]:
    """Hold a user's lock for the duration of the context.

    Yields False when another request already owns the lock, otherwise True.
    """
    token = await acquire(user_id)
    if token is None:
        yield False
        return

    renewal_task = asyncio.create_task(_renew_loop(user_id, token))
    try:
        yield True
    finally:
        renewal_task.cancel()
        with suppress(asyncio.CancelledError):
            await renewal_task

        try:
            released = await release(user_id, token)
            if not released:
                logger.warning("Lock for user %s was no longer owned at release", user_id)
        except Exception:
            # Do not mask the request's original outcome with a Redis cleanup error.
            logger.exception("Failed to release lock for user %s", user_id)
