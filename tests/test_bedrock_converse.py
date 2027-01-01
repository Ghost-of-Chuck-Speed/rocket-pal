"""Tests for Bedrock tool execution, retries, and response parsing."""
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.agent import bedrock_converse
from app.agent.bedrock_converse import (
    BedrockError,
    BedrockResponseError,
    BedrockUnavailableError,
    _execute_tool,
    _extract_output_message,
    _extract_text,
    _post_with_retries,
    run,
)
from app.config import settings


@pytest.mark.asyncio
async def test_execute_tool_flat_input():
    mock_fn = AsyncMock(return_value=[])
    with patch("app.agent.bedrock_converse._TOOLS", {"search_code": mock_fn}):
        result = await _execute_tool("search_code", {"query": "fips"})
    mock_fn.assert_awaited_once_with(query="fips")
    assert "[]" in result


@pytest.mark.asyncio
async def test_execute_tool_arguments_wrapped_input():
    """Models that wrap inputs under an 'arguments' key are normalized."""
    mock_fn = AsyncMock(return_value=[])
    with patch("app.agent.bedrock_converse._TOOLS", {"search_code": mock_fn}):
        result = await _execute_tool(
            "search_code", {"arguments": {"query": "fips", "repo": "org/repo"}}
        )
    mock_fn.assert_awaited_once_with(query="fips", repo="org/repo")
    assert "[]" in result


@pytest.mark.asyncio
async def test_execute_tool_unknown_tool():
    result = await _execute_tool("nonexistent_tool", {"foo": "bar"})
    assert "Unknown tool" in result


@pytest.mark.asyncio
async def test_execute_tool_tool_exception_returns_error_string():
    """Exceptions from tool functions are caught and returned as strings."""
    mock_fn = AsyncMock(side_effect=RuntimeError("boom"))
    with patch("app.agent.bedrock_converse._TOOLS", {"search_code": mock_fn}):
        result = await _execute_tool("search_code", {"query": "fips"})
    assert "Tool error" in result
    assert "boom" in result


def test_extract_text_joins_text_blocks_and_ignores_other_blocks():
    message = {
        "content": [
            {"text": "first"},
            {"toolUse": {"name": "search_code"}},
            {"text": "second"},
            {"text": ""},
        ]
    }
    assert _extract_text(message) == "first\nsecond"


def test_extract_output_message_rejects_missing_output():
    with pytest.raises(BedrockResponseError):
        _extract_output_message({})


def test_extract_output_message_normalizes_role_and_content():
    message = _extract_output_message(
        {"output": {"message": {"content": [{"text": "hello"}, "invalid"]}}}
    )
    assert message["role"] == "assistant"
    assert message["content"] == [{"text": "hello"}]


def _response(
    status_code: int,
    payload: dict | None = None,
    *,
    text: str = "",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    request = httpx.Request("POST", "https://bedrock.test/converse")
    if payload is not None:
        return httpx.Response(
            status_code,
            json=payload,
            headers=headers,
            request=request,
        )
    return httpx.Response(status_code, text=text, headers=headers, request=request)


@pytest.mark.asyncio
async def test_post_with_retries_retries_transient_http_error(monkeypatch):
    monkeypatch.setattr(settings, "bedrock_max_retries", 2)
    client = AsyncMock()
    client.post.side_effect = [
        _response(503, text="unavailable"),
        _response(200, {"output": {"message": {"content": []}}}),
    ]

    with patch.object(bedrock_converse.asyncio, "sleep", new=AsyncMock()) as mock_sleep:
        data = await _post_with_retries(client, "https://bedrock.test", {}, {})

    assert data["output"]["message"]["content"] == []
    assert client.post.await_count == 2
    mock_sleep.assert_awaited_once()


@pytest.mark.asyncio
async def test_post_with_retries_does_not_retry_client_error(monkeypatch):
    monkeypatch.setattr(settings, "bedrock_max_retries", 2)
    client = AsyncMock()
    client.post.return_value = _response(400, text="bad request")

    with pytest.raises(BedrockError, match="rejected"):
        await _post_with_retries(client, "https://bedrock.test", {}, {})

    assert client.post.await_count == 1


@pytest.mark.asyncio
async def test_post_with_retries_raises_after_throttling_retries(monkeypatch):
    monkeypatch.setattr(settings, "bedrock_max_retries", 1)
    client = AsyncMock()
    client.post.return_value = _response(429, text="throttled")

    with (
        patch.object(bedrock_converse.asyncio, "sleep", new=AsyncMock()),
        pytest.raises(BedrockUnavailableError, match="busy"),
    ):
        await _post_with_retries(client, "https://bedrock.test", {}, {})

    assert client.post.await_count == 2


class _FakeAsyncClient:
    def __init__(self, response: httpx.Response):
        self._response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, *args, **kwargs):
        return self._response


@pytest.mark.asyncio
async def test_run_handles_empty_model_response():
    response = _response(
        200,
        {
            "stopReason": "end_turn",
            "output": {"message": {"role": "assistant", "content": []}},
        },
    )
    fake_client = _FakeAsyncClient(response)

    with patch.object(bedrock_converse.httpx, "AsyncClient", return_value=fake_client):
        result = await run("hello", [])

    assert "empty response" in result


@pytest.mark.asyncio
async def test_run_does_not_return_partial_text_when_token_limit_is_reached():
    response = _response(
        200,
        {
            "stopReason": "max_tokens",
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [{"text": "This answer was truncated"}],
                }
            },
        },
    )
    fake_client = _FakeAsyncClient(response)

    with patch.object(bedrock_converse.httpx, "AsyncClient", return_value=fake_client):
        result = await run("hello", [])

    assert "cut off" in result
    assert "This answer was truncated" not in result


@pytest.mark.asyncio
async def test_run_handles_malformed_model_response():
    response = _response(200, {"unexpected": True})
    fake_client = _FakeAsyncClient(response)

    with patch.object(bedrock_converse.httpx, "AsyncClient", return_value=fake_client):
        result = await run("hello", [])

    assert "unexpected response" in result
