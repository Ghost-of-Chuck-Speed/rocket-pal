import asyncio
import logging
import secrets

from fastapi import BackgroundTasks, FastAPI, HTTPException, status

from app import history, lock
from app.agent import runner
from app.config import settings
from app.models import RocketChatWebhook
from app.rocketchat import post_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(title="rocket-pal", docs_url=None, redoc_url=None)

_ERROR_MESSAGE = "_Something went wrong — please try again._"
_EMPTY_RESPONSE = "I received an empty response from the AI backend. Please try again."
_TIMEOUT_MESSAGE = (
    "_This request took too long and was stopped. Any GitHub operation already in "
    "progress may still complete; please check before retrying._"
)


def _valid_webhook_token(token: str) -> bool:
    expected = settings.rocketchat_webhook_token
    if not expected:
        return False
    return secrets.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


async def _run_agent(user_text: str, user_id: str, channel_id: str) -> str:
    hist = await history.get(user_id, channel_id)
    return await runner.run(user_text, hist)


@app.post("/webhook", status_code=status.HTTP_200_OK)
async def webhook(payload: RocketChatWebhook, background_tasks: BackgroundTasks) -> dict[str, str]:
    if not _valid_webhook_token(payload.token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    if payload.bot:
        return {"status": "ignored"}

    if payload.channel_id not in settings.allowed_channel_ids_list:
        return {"status": "ignored"}

    if payload.user_name not in settings.allowed_usernames_list:
        logger.warning("Rejected message from unlisted user %s", payload.user_name)
        return {"status": "ignored"}

    background_tasks.add_task(_handle, payload)
    return {"status": "queued"}


async def _handle(payload: RocketChatWebhook) -> None:
    user_id = payload.user_id
    channel_id = payload.channel_id
    user_text = payload.text.strip()

    if not user_text:
        return

    async with lock.hold(user_id) as acquired:
        if not acquired:
            await post_message(
                channel_id,
                "_Still thinking about your previous question — please wait._",
            )
            return

        try:
            try:
                response = await asyncio.wait_for(
                    _run_agent(user_text, user_id, channel_id),
                    timeout=settings.agent_total_timeout_seconds,
                )
            except TimeoutError:
                logger.error(
                    "Agent request timed out after %.1f seconds for user %s in channel %s",
                    settings.agent_total_timeout_seconds,
                    user_id,
                    channel_id,
                )
                try:
                    await post_message(channel_id, _TIMEOUT_MESSAGE)
                except Exception:
                    logger.exception(
                        "Failed to post timeout message for user %s in channel %s",
                        user_id,
                        channel_id,
                    )
                return
            except Exception:
                logger.exception("Agent error for user %s", user_id)
                try:
                    await post_message(channel_id, _ERROR_MESSAGE)
                except Exception:
                    logger.exception(
                        "Failed to post error message for user %s in channel %s",
                        user_id,
                        channel_id,
                    )
                return

            if not response.strip():
                response = _EMPTY_RESPONSE

            await post_message(channel_id, response)
            await history.append(user_id, user_text, response, channel_id)
        except Exception:
            # The original error has already been logged with its traceback.
            logger.exception(
                "Failed to deliver response for user %s in channel %s",
                user_id,
                channel_id,
            )