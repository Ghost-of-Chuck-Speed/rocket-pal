"""Provider-agnostic runner.

Bedrock  → httpx + Bearer token via bedrock_converse (no boto3/SigV4).
Anthropic → not yet implemented (raise NotImplementedError).
"""
import logging

from app.agent import bedrock_converse
from app.config import settings
from app.models import HistoryMessage

logger = logging.getLogger(__name__)


async def run(user_text: str, history: list[HistoryMessage]) -> str:
    if settings.provider == "bedrock":
        return await bedrock_converse.run(user_text, history)
    raise NotImplementedError(
        f"Provider '{settings.provider}' is not yet implemented. Use provider=bedrock."
    )
