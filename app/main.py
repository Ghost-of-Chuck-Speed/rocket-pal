import logging

from fastapi import BackgroundTasks, FastAPI, HTTPException, status

from app import history, lock
from app.agent import runner
from app.config import settings
from app.models import RocketChatWebhook
from app.rocketchat import post_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(title="rocket-pal", docs_url=None, redoc_url=None)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhook", status_code=status.HTTP_200_OK)
async def webhook(payload: RocketChatWebhook, background_tasks: BackgroundTasks) -> dict[str, str]:
    if payload.token != settings.rocketchat_webhook_token:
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

    if not await lock.acquire(user_id):
        await post_message(channel_id, "_Still thinking about your previous question — please wait._")
        return

    try:
        hist = await history.get(user_id)

        try:
            response = await runner.run(user_text, hist)
        except Exception:
            logger.exception("Agent error for user %s", user_id)
            await post_message(channel_id, "_Something went wrong — please try again._")
            return

        await post_message(channel_id, response)
        await history.append(user_id, user_text, response)

    finally:
        await lock.release(user_id)
