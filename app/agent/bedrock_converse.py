"""httpx-based Bedrock Converse API client using Bearer token auth.

Implements a full agent loop with tool calling against the Bedrock Converse API.
Bypasses boto3/SigV4 entirely — the Bedrock API key is a Bearer token.
"""
import json
import logging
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

_TOOLS = {
    "search_code": search_code,
    "read_file": read_file,
    "list_repo_files": list_repo_files,
    "create_branch": create_branch,
    "create_or_update_file": create_or_update_file,
    "create_pull_request": create_pull_request,
}


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return str(obj)


async def _execute_tool(name: str, tool_input: dict[str, Any]) -> str:
    fn = _TOOLS.get(name)
    if fn is None:
        return f"Unknown tool: {name}"
    try:
        result = await fn(**tool_input)
        return json.dumps(result, default=_json_default)
    except Exception as e:
        logger.exception("Tool %s failed", name)
        return f"Tool error: {e}"


async def run(user_text: str, history: list[HistoryMessage]) -> str:
    url = f"https://bedrock-runtime.{settings.aws_region}.amazonaws.com/model/{settings.model_id}/converse"
    headers = {
        "Authorization": f"Bearer {settings.aws_bearer_token}",
        "Content-Type": "application/json",
    }

    # Build message list in Bedrock Converse format
    messages: list[dict[str, Any]] = [
        {"role": m.role, "content": [{"text": m.content}]} for m in history
    ]
    messages.append({"role": "user", "content": [{"text": user_text}]})

    async with httpx.AsyncClient(timeout=120) as client:
        for _ in range(_MAX_ITERATIONS):
            body: dict[str, Any] = {
                "system": [{"text": _SYSTEM_PROMPT}],
                "messages": messages,
                "toolConfig": {"tools": _TOOL_SPECS},
            }

            resp = await client.post(url, headers=headers, json=body)
            if resp.status_code == 401:
                logger.error("Bedrock 401 — Bearer token likely expired")
                return "⚠️ AI backend credentials have expired. Please ask an admin to rotate the AWS Bearer token."
            if resp.status_code == 403:
                logger.error("Bedrock 403 — %s", resp.text)
                return "⚠️ AI backend access denied. Please ask an admin to check IAM permissions."
            resp.raise_for_status()
            data = resp.json()

            stop_reason = data.get("stopReason", "end_turn")
            output_msg = data["output"]["message"]
            messages.append(output_msg)

            if stop_reason == "end_turn":
                for block in output_msg.get("content", []):
                    if "text" in block:
                        return block["text"]
                return ""

            if stop_reason == "tool_use":
                tool_results: list[dict[str, Any]] = []
                for block in output_msg.get("content", []):
                    if "toolUse" in block:
                        tu = block["toolUse"]
                        result_text = await _execute_tool(tu["name"], tu.get("input", {}))
                        tool_results.append({
                            "toolResult": {
                                "toolUseId": tu["toolUseId"],
                                "content": [{"text": result_text}],
                            }
                        })
                messages.append({"role": "user", "content": tool_results})
                continue

            # max_tokens or other stop reason — return whatever text is there
            for block in output_msg.get("content", []):
                if "text" in block:
                    return block["text"]
            break

    return "I reached the maximum reasoning steps. Please try a simpler request."
