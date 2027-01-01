"""httpx-based Bedrock Converse API client using Bearer token auth.

Implements a full agent loop with tool calling against the Bedrock Converse API.
Bypasses boto3/SigV4 entirely — the Bedrock API key is a Bearer token.
"""
import asyncio
import json
import logging
from collections.abc import Callable, Coroutine
from typing import Any

import httpx

from app.agent.tools.github import (
    create_branch,
    create_or_update_file,
    create_pull_request,
    list_repo_files,
    read_file,
    search_code,
)
from app.config import settings
from app.models import HistoryMessage

logger = logging.getLogger(__name__)

_MAX_ITERATIONS = settings.agent_max_iterations
_EMPTY_RESPONSE = "I received an empty response from the AI backend. Please try again."
_INCOMPLETE_TOOL_RESPONSE = (
    "The AI backend returned an incomplete tool call. Please try again."
)
_SYSTEM_PROMPT = """You are Rocket-Pal, a helpful AI assistant embedded in a private Rocket.Chat channel.
You have access to GitHub to search and read source code, and to create branches, commit files, and open pull requests.
Be concise. When showing code, use markdown code blocks with the language tag.
If you don't know something, say so rather than guessing.

GitHub safety rules — follow these without exception:
- NEVER commit directly to main, master, or any other protected branch. Always create a feature branch first.
- Branch names you create must be prefixed with "rocket-pal/" (e.g. rocket-pal/fix-login-timeout).
- When creating a pull request: create branch → commit file changes → open PR. Always in that order.
- Do not force-push or delete branches."""

# Tool definitions for Bedrock Converse API toolConfig
_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "toolSpec": {
            "name": "search_code",
            "description": "Search GitHub for code matching a query. Optionally scoped to a specific repo (owner/name).",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query"},
                        "repo": {"type": "string", "description": "Optional repo in owner/name format"},
                    },
                    "required": ["query"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "read_file",
            "description": "Read the contents of a file from a GitHub repository.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "repo": {"type": "string", "description": "Repository in owner/name format"},
                        "path": {"type": "string", "description": "File path within the repo"},
                        "ref": {"type": "string", "description": "Branch or commit ref (default: main)"},
                    },
                    "required": ["repo", "path"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "list_repo_files",
            "description": "List files and directories at a path in a GitHub repository.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "repo": {"type": "string", "description": "Repository in owner/name format"},
                        "path": {"type": "string", "description": "Directory path (default: root)"},
                        "ref": {"type": "string", "description": "Branch or commit ref (default: main)"},
                    },
                    "required": ["repo"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "create_branch",
            "description": "Create a new branch in a GitHub repository from an existing ref.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "repo": {"type": "string", "description": "Repository in owner/name format"},
                        "branch": {"type": "string", "description": "Name of the new branch to create"},
                        "from_ref": {"type": "string", "description": "Branch or commit to create from (default: main)"},
                    },
                    "required": ["repo", "branch"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "create_or_update_file",
            "description": "Create or update a file in a GitHub repository on a specific branch.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "repo": {"type": "string", "description": "Repository in owner/name format"},
                        "path": {"type": "string", "description": "File path within the repo"},
                        "content": {"type": "string", "description": "Full file content as a string"},
                        "message": {"type": "string", "description": "Commit message"},
                        "branch": {"type": "string", "description": "Branch to commit to"},
                    },
                    "required": ["repo", "path", "content", "message", "branch"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "create_pull_request",
            "description": "Open a pull request in a GitHub repository.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "repo": {"type": "string", "description": "Repository in owner/name format"},
                        "title": {"type": "string", "description": "PR title"},
                        "body": {"type": "string", "description": "PR description / body"},
                        "head": {"type": "string", "description": "Branch containing the changes"},
                        "base": {"type": "string", "description": "Branch to merge into (default: main)"},
                    },
                    "required": ["repo", "title", "body", "head"],
                }
            },
        }
    },
]

_TOOLS: dict[str, Callable[..., Coroutine[Any, Any, Any]]] = {
    "search_code": search_code,
    "read_file": read_file,
    "list_repo_files": list_repo_files,
    "create_branch": create_branch,
    "create_or_update_file": create_or_update_file,
    "create_pull_request": create_pull_request,
}


class BedrockError(RuntimeError):
    """Base class for errors that can be reported safely to the user."""


class BedrockAuthError(BedrockError):
    """Authentication or authorization failure."""


class BedrockUnavailableError(BedrockError):
    """Transient network, throttling, or service failure."""


class BedrockResponseError(BedrockError):
    """Malformed or unexpected response payload."""


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return str(obj)


def _retry_delay(attempt: int, response: httpx.Response | None = None) -> float:
    """Return a bounded delay, honoring Retry-After when it is a number of seconds."""
    max_delay = max(0.0, settings.bedrock_retry_max_seconds)
    if response is not None:
        retry_after = response.headers.get("retry-after")
        if retry_after is not None:
            try:
                return min(max(0.0, float(retry_after)), max_delay)
            except ValueError:
                pass
    base = max(0.0, settings.bedrock_retry_base_seconds)
    return min(base * (2**attempt), max_delay)


async def _post_with_retries(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
) -> dict[str, Any]:
    """POST a Converse request with bounded retries for transient failures."""
    attempts = max(1, settings.bedrock_max_retries + 1)

    for attempt in range(attempts):
        try:
            response = await client.post(url, headers=headers, json=body)
        except httpx.RequestError as exc:
            if attempt + 1 < attempts:
                delay = _retry_delay(attempt)
                logger.warning(
                    "Bedrock request failed (%s); retrying in %.2fs",
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            logger.error("Bedrock request failed after %d attempts: %s", attempts, exc)
            raise BedrockUnavailableError(
                "The AI backend is unreachable right now. Please try again shortly."
            ) from exc

        if response.status_code == 401:
            logger.error("Bedrock 401 — Bearer token likely expired")
            raise BedrockAuthError(
                "⚠️ AI backend credentials have expired. Please ask an admin to rotate "
                "the AWS Bearer token."
            )
        if response.status_code == 403:
            logger.error("Bedrock 403 — %s", response.text[:500])
            raise BedrockAuthError(
                "⚠️ AI backend access denied. Please ask an admin to check IAM permissions."
            )

        transient = response.status_code == 408 or response.status_code == 429 or (
            response.status_code >= 500
        )
        if transient:
            if attempt + 1 < attempts:
                delay = _retry_delay(attempt, response)
                logger.warning(
                    "Bedrock returned HTTP %d; retrying in %.2fs",
                    response.status_code,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            logger.error(
                "Bedrock returned HTTP %d after %d attempts: %s",
                response.status_code,
                attempts,
                response.text[:500],
            )
            if response.status_code == 429:
                raise BedrockUnavailableError(
                    "The AI backend is busy right now. Please try again in a moment."
                )
            raise BedrockUnavailableError(
                "The AI backend is temporarily unavailable. Please try again shortly."
            )

        if not response.is_success:
            logger.error(
                "Bedrock returned HTTP %d: %s",
                response.status_code,
                response.text[:500],
            )
            raise BedrockError(
                "The AI backend rejected the request. Please ask an admin to check "
                "the model configuration."
            )

        try:
            data = response.json()
        except ValueError as exc:
            logger.error("Bedrock returned a non-JSON response")
            raise BedrockResponseError(
                "The AI backend returned an unreadable response. Please try again."
            ) from exc
        if not isinstance(data, dict):
            logger.error("Bedrock returned an unexpected JSON payload")
            raise BedrockResponseError(
                "The AI backend returned an unexpected response. Please try again."
            )
        return data

    raise BedrockUnavailableError("The AI backend is temporarily unavailable.")


def _extract_output_message(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize the assistant message in a Converse response."""
    output = data.get("output")
    if not isinstance(output, dict):
        logger.error("Bedrock response is missing an output object")
        raise BedrockResponseError(
            "The AI backend returned an unexpected response. Please try again."
        )
    message = output.get("message")
    if not isinstance(message, dict):
        logger.error("Bedrock response is missing output.message")
        raise BedrockResponseError(
            "The AI backend returned an unexpected response. Please try again."
        )

    normalized = dict(message)
    if not isinstance(normalized.get("role"), str):
        normalized["role"] = "assistant"
    content = normalized.get("content", [])
    if not isinstance(content, list):
        logger.error("Bedrock output.message.content is not a list")
        raise BedrockResponseError(
            "The AI backend returned an unexpected response. Please try again."
        )
    normalized["content"] = [block for block in content if isinstance(block, dict)]
    return normalized


def _extract_text(message: dict[str, Any]) -> str:
    parts: list[str] = []
    for block in message.get("content", []):
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text)
    return "\n".join(parts)


async def _execute_tool(name: str, tool_input: dict[str, Any]) -> str:
    fn = _TOOLS.get(name)
    if fn is None:
        return f"Unknown tool: {name}"
    # Some models wrap an otherwise valid input object under an "arguments" key.
    if set(tool_input) == {"arguments"} and isinstance(tool_input.get("arguments"), dict):
        tool_input = tool_input["arguments"]
    try:
        result = await fn(**tool_input)
        return json.dumps(result, default=_json_default)
    except Exception as exc:
        logger.exception("Tool %s failed", name)
        return f"Tool error: {exc}"


async def run(user_text: str, history: list[HistoryMessage]) -> str:
    url = (
        f"https://bedrock-runtime.{settings.aws_region}.amazonaws.com/model/"
        f"{settings.model_id}/converse"
    )
    headers = {
        "Authorization": f"Bearer {settings.aws_bearer_token}",
        "Content-Type": "application/json",
    }

    messages: list[dict[str, Any]] = [
        {"role": m.role, "content": [{"text": m.content}]} for m in history
    ]
    messages.append({"role": "user", "content": [{"text": user_text}]})

    timeout = httpx.Timeout(settings.bedrock_request_timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for _ in range(_MAX_ITERATIONS):
            body: dict[str, Any] = {
                "system": [{"text": _SYSTEM_PROMPT}],
                "messages": messages,
                "toolConfig": {"tools": _TOOL_SPECS},
            }

            try:
                data = await _post_with_retries(client, url, headers, body)
                output_msg = _extract_output_message(data)
            except BedrockError as exc:
                return str(exc)

            messages.append(output_msg)
            stop_reason = data.get("stopReason", "end_turn")

            if stop_reason == "end_turn":
                return _extract_text(output_msg) or _EMPTY_RESPONSE

            if stop_reason == "tool_use":
                tool_uses = [
                    block["toolUse"]
                    for block in output_msg["content"]
                    if isinstance(block.get("toolUse"), dict)
                ]
                if not tool_uses:
                    logger.error("Bedrock returned tool_use without any toolUse blocks")
                    return _INCOMPLETE_TOOL_RESPONSE

                tool_results: list[dict[str, Any]] = []
                for tool_use in tool_uses:
                    name = tool_use.get("name")
                    tool_use_id = tool_use.get("toolUseId")
                    tool_input = tool_use.get("input", {})
                    if not isinstance(name, str) or not isinstance(tool_use_id, str):
                        logger.error("Bedrock returned a malformed toolUse block")
                        return _INCOMPLETE_TOOL_RESPONSE
                    if not isinstance(tool_input, dict):
                        result_text = f"Tool error: input for {name} must be an object"
                    else:
                        result_text = await _execute_tool(name, tool_input)
                    tool_results.append(
                        {
                            "toolResult": {
                                "toolUseId": tool_use_id,
                                "content": [{"text": result_text}],
                            }
                        }
                    )

                messages.append({"role": "user", "content": tool_results})
                continue

            if stop_reason == "max_tokens":
                return (
                    "My response was cut off before I could produce an answer. "
                    "Please try again."
                )

            text = _extract_text(output_msg)
            if text:
                return text
            logger.warning("Bedrock returned stop reason %r without text", stop_reason)
            return _EMPTY_RESPONSE

    return "I reached the maximum reasoning steps. Please try a simpler request."
