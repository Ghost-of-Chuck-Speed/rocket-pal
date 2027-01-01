"""Tests for app.agent.tools.github — search results and write safety."""
from unittest.mock import MagicMock, patch

import pytest

from app.agent.tools.github import (
    SearchResult,
    create_branch,
    create_or_update_file,
    create_pull_request,
    search_code,
)
from app.config import settings


def _make_result(i: int) -> MagicMock:
    result = MagicMock()
    result.repository.full_name = f"org/repo{i}"
    result.path = f"file{i}.py"
    result.html_url = f"https://github.com/org/repo{i}/blob/main/file{i}.py"
    return result


def _paginatedlist_raising_indexerror(items: list) -> MagicMock:
    """Return a mock that raises IndexError partway through iteration."""

    def bad_iter():
        yield from items
        raise IndexError("list index out of range")

    paginated = MagicMock()
    paginated.__iter__ = MagicMock(side_effect=bad_iter)
    return paginated


@pytest.mark.asyncio
async def test_search_code_zero_results():
    paginated = MagicMock()
    paginated.__iter__ = MagicMock(return_value=iter([]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = paginated
        results = await search_code("fips rocketchat")
    assert results == []


@pytest.mark.asyncio
async def test_search_code_one_result():
    paginated = MagicMock()
    paginated.__iter__ = MagicMock(return_value=iter([_make_result(0)]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = paginated
        results = await search_code("fips rocketchat")
    assert len(results) == 1
    assert isinstance(results[0], SearchResult)


@pytest.mark.asyncio
async def test_search_code_fewer_than_ten_results():
    paginated = MagicMock()
    paginated.__iter__ = MagicMock(return_value=iter([_make_result(i) for i in range(5)]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = paginated
        results = await search_code("fips rocketchat")
    assert len(results) == 5


@pytest.mark.asyncio
async def test_search_code_more_than_ten_results_truncated():
    paginated = MagicMock()
    paginated.__iter__ = MagicMock(return_value=iter([_make_result(i) for i in range(25)]))
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = paginated
        results = await search_code("fips rocketchat")
    assert len(results) == 10


@pytest.mark.asyncio
async def test_search_code_indexerror_returns_partial():
    """PyGithub PaginatedList raises IndexError mid-iteration; partial results returned."""
    paginated = _paginatedlist_raising_indexerror([_make_result(i) for i in range(3)])
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = paginated
        results = await search_code("fips rocketchat")
    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_code_indexerror_on_empty_returns_empty():
    """IndexError with no items yielded before the raise returns empty list."""
    paginated = _paginatedlist_raising_indexerror([])
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.search_code.return_value = paginated
        results = await search_code("fips rocketchat")
    assert results == []


@pytest.mark.asyncio
async def test_writes_disabled_without_repo_allowlist(monkeypatch):
    monkeypatch.setattr(settings, "github_write_repos", "")
    result = await create_or_update_file(
        "org/repo", "file.txt", "content", "message", "rocket-pal/test"
    )
    assert "writes are disabled" in result


@pytest.mark.asyncio
async def test_write_repo_not_in_allowlist(monkeypatch):
    monkeypatch.setattr(settings, "github_write_repos", "org/allowed")
    result = await create_or_update_file(
        "org/other", "file.txt", "content", "message", "rocket-pal/test"
    )
    assert "not allowed" in result


@pytest.mark.asyncio
async def test_create_branch_rejects_unprefixed_branch(monkeypatch):
    monkeypatch.setattr(settings, "github_write_repos", "org/repo")
    with patch("app.agent.tools.github._client") as mock_client:
        result = await create_branch("org/repo", "main")
    assert "not writable" in result
    mock_client.assert_not_called()


@pytest.mark.asyncio
async def test_create_branch_accepts_feature_branch(monkeypatch):
    monkeypatch.setattr(settings, "github_write_repos", "org/repo")
    gh_repo = MagicMock()
    gh_repo.get_branch.return_value.commit.sha = "abc123"
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.get_repo.return_value = gh_repo
        result = await create_branch("org/repo", "rocket-pal/test")
    assert "created" in result
    gh_repo.create_git_ref.assert_called_once_with(
        ref="refs/heads/rocket-pal/test", sha="abc123"
    )


@pytest.mark.asyncio
async def test_create_or_update_file_rejects_protected_branch(monkeypatch):
    monkeypatch.setattr(settings, "github_write_repos", "org/repo")
    gh_repo = MagicMock()
    gh_repo.get_branch.return_value = MagicMock(protected=True)
    with patch("app.agent.tools.github._client") as mock_client:
        mock_client.return_value.get_repo.return_value = gh_repo
        result = await create_or_update_file(
            "org/repo", "file.txt", "content", "message", "rocket-pal/prod"
        )
    assert "protected" in result
    gh_repo.get_contents.assert_not_called()


@pytest.mark.asyncio
async def test_create_pull_request_rejects_unprefixed_head(monkeypatch):
    monkeypatch.setattr(settings, "github_write_repos", "org/repo")
    with patch("app.agent.tools.github._client") as mock_client:
        result = await create_pull_request(
            "org/repo", "Title", "Body", "feature-branch", "main"
        )
    assert "not writable" in result
    mock_client.assert_not_called()