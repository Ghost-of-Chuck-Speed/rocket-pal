"""GitHub tools backed by PyGithub.

The public functions are async for the agent runtime, but PyGithub performs
blocking network and retry work. Each call is therefore dispatched to a worker
thread so it cannot stall FastAPI, Bedrock calls, or lock renewal.
"""
import asyncio
import logging
import threading
from itertools import islice

from github import Github, GithubException
from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger(__name__)

_thread_state = threading.local()
_WRITE_BRANCH_PREFIX = "rocket-pal/"
_PROTECTED_BRANCH_NAMES = frozenset({"main", "master"})
_INVALID_BRANCH_CHARS = frozenset(" ~^:?*[\\")


class WritePolicyError(ValueError):
    """Raised when a requested GitHub write violates the bot's safety policy."""


def _client() -> Github:
    # A Github instance owns request state, so keep one per worker thread.
    client = getattr(_thread_state, "client", None)
    if client is None:
        client = Github(settings.github_token)
        _thread_state.client = client
    return client


class FileResult(BaseModel):
    path: str
    content: str
    sha: str


class SearchResult(BaseModel):
    repo: str
    path: str
    url: str


class PullRequestResult(BaseModel):
    number: int
    url: str
    title: str


def _require_write_repo(repo: str) -> None:
    allowed = {item.casefold() for item in settings.github_write_repos_list}
    if not allowed:
        raise WritePolicyError(
            "GitHub writes are disabled; configure GITHUB_WRITE_REPOS with an allowlist."
        )
    if repo.casefold() not in allowed:
        raise WritePolicyError(f"Writes to repository '{repo}' are not allowed.")


def _require_feature_branch(branch: str) -> None:
    if branch in _PROTECTED_BRANCH_NAMES or not branch.startswith(_WRITE_BRANCH_PREFIX):
        raise WritePolicyError(
            f"Branch '{branch}' is not writable; use a '{_WRITE_BRANCH_PREFIX}' feature branch."
        )
    if (
        branch == _WRITE_BRANCH_PREFIX
        or branch.endswith(("/", "."))
        or "//" in branch
        or ".." in branch
        or "@{" in branch
        or any(char in _INVALID_BRANCH_CHARS or ord(char) < 32 for char in branch)
        or any(part.startswith(".") or part.endswith(".lock") for part in branch.split("/"))
    ):
        raise WritePolicyError(f"Branch '{branch}' is not a valid feature branch name.")


def _require_unprotected_branch(gh_repo: object, branch: str) -> None:
    try:
        remote_branch = gh_repo.get_branch(branch)  # type: ignore[attr-defined]
    except GithubException as exc:
        if exc.status == 404:
            raise WritePolicyError(
                f"Branch '{branch}' does not exist; create it before committing."
            ) from exc
        raise
    if bool(getattr(remote_branch, "protected", False)):
        raise WritePolicyError(f"Branch '{branch}' is protected and cannot be committed to.")


def _search_code_sync(query: str, repo: str | None) -> list[SearchResult]:
    q = query if not repo else f"{query} repo:{repo}"
    try:
        results = _client().search_code(q)
        items: list[SearchResult] = []
        try:
            for result in islice(results, 10):
                items.append(
                    SearchResult(
                        repo=result.repository.full_name,
                        path=result.path,
                        url=result.html_url,
                    )
                )
        except IndexError:
            # PyGithub's PaginatedList can raise while fetching a sparse page.
            logger.warning(
                "PyGithub failed while iterating code-search results; returning partial results",
                exc_info=True,
            )
        return items
    except GithubException as exc:
        logger.warning("GitHub search error: %s", exc)
        return []


async def search_code(query: str, repo: str | None = None) -> list[SearchResult]:
    """Search GitHub for code matching *query*. Optionally scoped to *repo* (owner/name)."""
    return await asyncio.to_thread(_search_code_sync, query, repo)


def _read_file_sync(repo: str, path: str, ref: str) -> FileResult | str:
    try:
        gh_repo = _client().get_repo(repo)
        file_obj = gh_repo.get_contents(path, ref=ref)
        if isinstance(file_obj, list):
            return f"Path '{path}' is a directory. Files: {[f.path for f in file_obj]}"
        return FileResult(
            path=file_obj.path,
            content=file_obj.decoded_content.decode("utf-8", errors="replace"),
            sha=file_obj.sha,
        )
    except GithubException as exc:
        return f"GitHub error: {exc.data.get('message', str(exc))}"


async def read_file(repo: str, path: str, ref: str = "main") -> FileResult | str:
    """Read a file from a GitHub repository. *repo* is owner/name."""
    return await asyncio.to_thread(_read_file_sync, repo, path, ref)


def _list_repo_files_sync(repo: str, path: str, ref: str) -> list[str]:
    try:
        gh_repo = _client().get_repo(repo)
        contents = gh_repo.get_contents(path, ref=ref)
        if not isinstance(contents, list):
            contents = [contents]
        return [item.path for item in contents]
    except GithubException as exc:
        return [f"Error: {exc.data.get('message', str(exc))}"]


async def list_repo_files(repo: str, path: str = "", ref: str = "main") -> list[str]:
    """List files and directories at *path* in a repository."""
    return await asyncio.to_thread(_list_repo_files_sync, repo, path, ref)


def _create_branch_sync(repo: str, branch: str, from_ref: str) -> str:
    try:
        _require_write_repo(repo)
        _require_feature_branch(branch)
        gh_repo = _client().get_repo(repo)
        source = gh_repo.get_branch(from_ref)
        gh_repo.create_git_ref(ref=f"refs/heads/{branch}", sha=source.commit.sha)
        return f"Branch '{branch}' created from '{from_ref}'."
    except WritePolicyError as exc:
        return f"GitHub safety error: {exc}"
    except GithubException as exc:
        return f"GitHub error: {exc.data.get('message', str(exc))}"


async def create_branch(repo: str, branch: str, from_ref: str = "main") -> str:
    """Create a new ``rocket-pal/`` branch in *repo* from *from_ref*."""
    return await asyncio.to_thread(_create_branch_sync, repo, branch, from_ref)


def _create_or_update_file_sync(
    repo: str,
    path: str,
    content: str,
    message: str,
    branch: str,
) -> str:
    try:
        _require_write_repo(repo)
        _require_feature_branch(branch)
        gh_repo = _client().get_repo(repo)
        _require_unprotected_branch(gh_repo, branch)
        encoded = content.encode("utf-8")
        try:
            existing = gh_repo.get_contents(path, ref=branch)
            if isinstance(existing, list):
                return f"Path '{path}' is a directory, cannot update."
            gh_repo.update_file(path, message, encoded, existing.sha, branch=branch)
            return f"Updated '{path}' on branch '{branch}'."
        except GithubException as exc:
            if exc.status != 404:
                raise
            gh_repo.create_file(path, message, encoded, branch=branch)
            return f"Created '{path}' on branch '{branch}'."
    except WritePolicyError as exc:
        return f"GitHub safety error: {exc}"
    except GithubException as exc:
        return f"GitHub error: {exc.data.get('message', str(exc))}"


async def create_or_update_file(
    repo: str,
    path: str,
    content: str,
    message: str,
    branch: str,
) -> str:
    """Create or update a file on a writable feature branch with a commit *message*."""
    return await asyncio.to_thread(
        _create_or_update_file_sync, repo, path, content, message, branch
    )


def _create_pull_request_sync(
    repo: str,
    title: str,
    body: str,
    head: str,
    base: str,
) -> PullRequestResult | str:
    try:
        _require_write_repo(repo)
        head_branch = head.split(":", 1)[1] if ":" in head else head
        _require_feature_branch(head_branch)
        gh_repo = _client().get_repo(repo)
        pr = gh_repo.create_pull(title=title, body=body, head=head, base=base)
        return PullRequestResult(number=pr.number, url=pr.html_url, title=pr.title)
    except WritePolicyError as exc:
        return f"GitHub safety error: {exc}"
    except GithubException as exc:
        return f"GitHub error: {exc.data.get('message', str(exc))}"


async def create_pull_request(
    repo: str,
    title: str,
    body: str,
    head: str,
    base: str = "main",
) -> PullRequestResult | str:
    """Open a pull request in *repo* from a ``rocket-pal/`` *head* branch."""
    return await asyncio.to_thread(
        _create_pull_request_sync, repo, title, body, head, base
    )