"""Rocket.Chat REST API client — used to post responses back to the channel."""
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


async def post_message(room_id: str, text: str) -> None:
    """Post a message, raising on transport, HTTP, or API-level failures."""
    url = f"{settings.rocketchat_url}/api/v1/chat.postMessage"
    headers = {
        "X-Auth-Token": settings.rocketchat_bot_token,
        "X-User-Id": settings.rocketchat_bot_user_id,
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            url,
            json={"roomId": room_id, "text": text},
            headers=headers,
        )

    if not response.is_success:
        logger.error(
            "Failed to post to Rocket.Chat: %s %s",
            response.status_code,
            response.text[:500],
        )
        response.raise_for_status()

    try:
        data = response.json()
    except ValueError:
        return
    if isinstance(data, dict) and data.get("success") is False:
        error = data.get("error") or data.get("message") or "unknown error"
        logger.error("Rocket.Chat rejected message: %s", error)
        raise RuntimeError(f"Rocket.Chat rejected message: {error}")