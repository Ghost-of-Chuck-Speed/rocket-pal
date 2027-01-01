from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.rocketchat import post_message


def _mock_client(response: httpx.Response) -> MagicMock:
    client = AsyncMock()
    client.post.return_value = response
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=client)
    context.__aexit__ = AsyncMock(return_value=None)
    return context


@pytest.mark.asyncio
async def test_post_message_raises_on_http_error():
    request = httpx.Request("POST", "http://rocketchat.test/api/v1/chat.postMessage")
    response = httpx.Response(500, text="boom", request=request)
    context = _mock_client(response)

    with (
        patch("app.rocketchat.httpx.AsyncClient", return_value=context),
        pytest.raises(httpx.HTTPStatusError),
    ):
        await post_message("room-id", "hello")


@pytest.mark.asyncio
async def test_post_message_raises_on_api_level_failure():
    request = httpx.Request("POST", "http://rocketchat.test/api/v1/chat.postMessage")
    response = httpx.Response(
        200,
        json={"success": False, "error": "not-allowed"},
        request=request,
    )
    context = _mock_client(response)

    with (
        patch("app.rocketchat.httpx.AsyncClient", return_value=context),
        pytest.raises(RuntimeError, match="not-allowed"),
    ):
        await post_message("room-id", "hello")


@pytest.mark.asyncio
async def test_post_message_succeeds_on_success_response():
    request = httpx.Request("POST", "http://rocketchat.test/api/v1/chat.postMessage")
    response = httpx.Response(200, json={"success": True}, request=request)
    context = _mock_client(response)

    with patch("app.rocketchat.httpx.AsyncClient", return_value=context):
        await post_message("room-id", "hello")