"""Rocket.Chat REST API client — used to post responses back to the channel."""
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


async def post_message(room_id: str, text: str) -> None:
    url = f"{settings.rocketchat_url}/api/v1/chat.postMessage"
    headers = {
        "X-Auth-Token": settings.rocketchat_bot_token,
        "X-User-Id": settings.rocketchat_bot_user_id,
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, json={"roomId": room_id, "text": text}, headers=headers)
        if not resp.is_success:
            logger.error("Failed to post to RC: %s %s", resp.status_code, resp.text)
