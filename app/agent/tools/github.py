"""GitHub tools — callable directly or registered as Pydantic AI tools."""
import logging

from github import Github, GithubException
from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger(__name__)

_gh: Github | None = None


def _client() -> Github:
    global _gh
    if _gh is None:
        _gh = Github(settings.github_token)
    return _gh


class FileResult(BaseModel):
    path: str
    content: str
    sha: str


class SearchResult(BaseModel):
    repo: str
    path: str
    url: str


async def search_code(query: str, repo: str | None = None) -> list[SearchResult]:
    """Search GitHub for code matching *query*. Optionally scoped to *repo* (owner/name)."""
    q = query if not repo else f"{query} repo:{repo}"
    try:
        results = _client().search_code(q)
        return [
            SearchResult(repo=r.repository.full_name, path=r.path, url=r.html_url)
            for r in list(results[:10])
        ]
    except GithubException as e:
        logger.warning("GitHub search error: %s", e)
        return []


async def read_file(repo: str, path: str, ref: str = "main") -> FileResult | str:
    """Read a file from a GitHub repository. *repo* is owner/name."""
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
    except GithubException as e:
        return f"GitHub error: {e.data.get('message', str(e))}"


async def list_repo_files(repo: str, path: str = "", ref: str = "main") -> list[str]:
    """List files and directories at *path* in a repository."""
    try:
        gh_repo = _client().get_repo(repo)
        contents = gh_repo.get_contents(path, ref=ref)
        if not isinstance(contents, list):
            contents = [contents]
        return [c.path for c in contents]
    except GithubException as e:
        return [f"Error: {e.data.get('message', str(e))}"]


class PullRequestResult(BaseModel):
    number: int
    url: str
    title: str


async def create_branch(repo: str, branch: str, from_ref: str = "main") -> str:
    """Create a new branch in *repo* from *from_ref*."""
    try:
        gh_repo = _client().get_repo(repo)
        source = gh_repo.get_branch(from_ref)
        gh_repo.create_git_ref(ref=f"refs/heads/{branch}", sha=source.commit.sha)
        return f"Branch '{branch}' created from '{from_ref}'."
    except GithubException as e:
        return f"GitHub error: {e.data.get('message', str(e))}"


async def create_or_update_file(
    repo: str,
    path: str,
    content: str,
    message: str,
    branch: str,
) -> str:
    """Create or update a file at *path* on *branch* with a commit *message*. *content* is the full file text."""
    try:
        gh_repo = _client().get_repo(repo)
        encoded = content.encode("utf-8")
        try:
            existing = gh_repo.get_contents(path, ref=branch)
            # file exists — update it
            if isinstance(existing, list):
                return f"Path '{path}' is a directory, cannot update."
            gh_repo.update_file(path, message, encoded, existing.sha, branch=branch)
            return f"Updated '{path}' on branch '{branch}'."
        except GithubException as e:
            if e.status != 404:
                raise
            gh_repo.create_file(path, message, encoded, branch=branch)
            return f"Created '{path}' on branch '{branch}'."
    except GithubException as e:
        return f"GitHub error: {e.data.get('message', str(e))}"


async def create_pull_request(
    repo: str,
    title: str,
    body: str,
    head: str,
    base: str = "main",
) -> PullRequestResult | str:
    """Open a pull request in *repo* from *head* branch into *base* branch."""
    try:
        gh_repo = _client().get_repo(repo)
        pr = gh_repo.create_pull(title=title, body=body, head=head, base=base)
        return PullRequestResult(number=pr.number, url=pr.html_url, title=pr.title)
    except GithubException as e:
        return f"GitHub error: {e.data.get('message', str(e))}"
