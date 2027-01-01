"""Tests for _execute_tool — flat vs arguments-wrapped input."""
import pytest
from unittest.mock import AsyncMock, patch

from app.agent.bedrock_converse import _execute_tool


@pytest.mark.asyncio
async def test_execute_tool_flat_input():
    mock_fn = AsyncMock(return_value=[])
    with patch("app.agent.bedrock_converse._TOOLS", {"search_code": mock_fn}):
        result = await _execute_tool("search_code", {"query": "fips"})
    mock_fn.assert_awaited_once_with(query="fips")
    assert "[]" in result


@pytest.mark.asyncio
async def test_execute_tool_arguments_wrapped_input():
    """Some models (e.g. us.amazon.ergo-1.0) wrap tool inputs under an 'arguments' key."""
    mock_fn = AsyncMock(return_value=[])
    with patch("app.agent.bedrock_converse._TOOLS", {"search_code": mock_fn}):
        result = await _execute_tool("search_code", {"arguments": {"query": "fips", "repo": "org/repo"}})
    mock_fn.assert_awaited_once_with(query="fips", repo="org/repo")
    assert "[]" in result


@pytest.mark.asyncio
async def test_execute_tool_unknown_tool():
    result = await _execute_tool("nonexistent_tool", {"foo": "bar"})
    assert "Unknown tool" in result


@pytest.mark.asyncio
async def test_execute_tool_tool_exception_returns_error_string():
    """Exceptions from tool functions are caught and returned as strings, not re-raised."""
    mock_fn = AsyncMock(side_effect=RuntimeError("boom"))
    with patch("app.agent.bedrock_converse._TOOLS", {"search_code": mock_fn}):
        result = await _execute_tool("search_code", {"query": "fips"})
    assert "Tool error" in result
    assert "boom" in result
