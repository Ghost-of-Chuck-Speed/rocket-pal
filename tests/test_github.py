"""Tests for app.agent.tools.github — search_code result-count edge cases."""
import pytest
from unittest.mock import MagicMock, patch

from app.agent.tools.github import SearchResult, search_code


def _make_result(i: int) -> MagicMock:
    r = MagicMock()
    r.repository.full_name = f"org/repo{i}"
    r.path = f"file{i}.py"
    r.html_url = f"https://github.com/org/repo{i}/blob/main/file{i}.py"
    return r


def _paginatedlist_raising_indexerror(items: list) -> MagicMock:
    """Return a mock that raises IndexError partway through iteration."""
    call_count = 0

    def bad_iter():
        nonlocal call_count
        for item in items:
            call_count += 1
            yield item
        raise IndexError("list index out of range")

    pl = MagicMock()
    pl.__iter__ = MagicMock(side_effect=bad_iter)
    return pl


@pytest.mark.asyncio
async def test_search_code_zero_results():
    pl = MagicMock()
    pl.__iter__ = MagicMock(return_value=iter([]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = pl
        results = await search_code("fips rocketchat")
    assert results == []


@pytest.mark.asyncio
async def test_search_code_one_result():
    pl = MagicMock()
    pl.__iter__ = MagicMock(return_value=iter([_make_result(0)]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = pl
        results = await search_code("fips rocketchat")
    assert len(results) == 1
    assert isinstance(results[0], SearchResult)


@pytest.mark.asyncio
async def test_search_code_fewer_than_ten_results():
    pl = MagicMock()
    pl.__iter__ = MagicMock(return_value=iter([_make_result(i) for i in range(5)]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = pl
        results = await search_code("fips rocketchat")
    assert len(results) == 5


@pytest.mark.asyncio
async def test_search_code_more_than_ten_results_truncated():
    pl = MagicMock()
    pl.__iter__ = MagicMock(return_value=iter([_make_result(i) for i in range(25)]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = pl
        results = await search_code("fips rocketchat")
    assert len(results) == 10


@pytest.mark.asyncio
async def test_search_code_indexerror_returns_partial():
    """PyGithub PaginatedList raises IndexError mid-iteration; partial results returned."""
    pl = _paginatedlist_raising_indexerror([_make_result(i) for i in range(3)])
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = pl
        results = await search_code("fips rocketchat")
    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_code_indexerror_on_empty_returns_empty():
    """IndexError with no items yielded before the raise returns empty list."""
    pl = _paginatedlist_raising_indexerror([])
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = pl
        results = await search_code("fips rocketchat")
    assert results == []
