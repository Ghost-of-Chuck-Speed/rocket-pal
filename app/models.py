from datetime import datetime
from pydantic import BaseModel, Field


class RocketChatWebhook(BaseModel):
    """Payload sent by a Rocket.Chat outgoing webhook."""
    token: str
    channel_id: str
    channel_name: str
    timestamp: datetime = Field(alias="ts")
    user_id: str
    user_name: str
    text: str
    bot: bool = False

    model_config = {"populate_by_name": True}


class HistoryMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str


