<div align="center">

# 🚀 Rocket-Pal

**Your private AI copilot for code questions, repository spelunking, and pull requests — right inside Rocket.Chat.**

Go from _“Where is this implemented?”_ to _“Here’s the PR”_ without leaving the conversation.

[![Build and push multi-arch image](https://github.com/Ghost-of-Chuck-Speed/rocket-pal/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/Ghost-of-Chuck-Speed/rocket-pal/actions/workflows/docker-publish.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ED?logo=docker&logoColor=white)
![AWS Bedrock](https://img.shields.io/badge/AI-AWS%20Bedrock-FF9900?logo=amazonaws&logoColor=white)

[Quick start](#-quick-start) · [Examples](#-things-you-can-ask)
· [Configuration](#%EF%B8%8F-configuration) · [Security](#-security-model)
· [Architecture](#-architecture) · [Development](#-development)

</div>

---

Rocket-Pal is a self-hosted AI agent service that connects a private Rocket.Chat
channel to your GitHub repositories. Mention it in chat to search and explain
code, inspect files, or prepare a pull request. It runs asynchronously, remembers
recent conversation context, and applies strict guardrails to every write.

It is deliberately small: a FastAPI service, Redis, and an agent loop powered by
the **AWS Bedrock Converse API**. No repository clone, shell access, or CI runner
is handed to the model.

## ✨ Why Rocket-Pal?

| | |
|---|---|
| 💬 **Chat-native** | Ask repository questions where your team already talks. Answers come back to the same Rocket.Chat channel. |
| 🧠 **Context-aware** | Keeps the latest conversation turns per user and channel, with configurable history limits and TTL. |
| 🐙 **GitHub-aware** | Searches code, reads files, lists directories, creates branches, commits changes, and opens pull requests through the GitHub API. |
| 🛡️ **Guarded by default** | Channel and username allowlists, webhook authentication, a repository write allowlist, feature-branch enforcement, and protected-branch checks. |
| ⚡ **Built for real requests** | Background processing, per-user concurrency locks, request deadlines, bounded retries, and friendly failure messages. |
| 🐳 **Container-native** | Run locally with Docker Compose or deploy the multi-architecture image built for `linux/amd64` and `linux/arm64`. |

## 🎯 Things you can ask

```text
Search octo-org/api for the webhook authentication logic and explain it.
```

```text
Read app/main.py in octo-org/rocket-pal and walk me through the request lifecycle.
```

```text
Find where Redis retries are configured and summarize the failure modes.
```

```text
Create rocket-pal/improve-readme in octo-org/api, add a troubleshooting section
to README.md, and open a pull request.
```

> [!NOTE]
> Read and search operations can access repositories visible to the configured
> GitHub token. Write operations additionally require an explicit repository
> allowlist. Rocket-Pal proposes changes through branches and pull requests; it
> does not merge them.

## 🏗️ Architecture

```mermaid
flowchart LR
    User([Rocket.Chat user]) -->|message| RC[Rocket.Chat]
    RC -->|outgoing webhook| API[FastAPI /webhook]
    API -->|authenticate and authorize| API
    API -->|per-user lock and history| Redis[(Redis)]
    API -->|background agent run| Agent[Agent runner]
    Agent -->|Converse API| Bedrock[AWS Bedrock]
    Bedrock -->|tool requests| Agent
    Agent -->|search, read, branch, commit, PR| GitHub[GitHub API]
    Agent -->|chat.postMessage| RC
```

1. A Rocket.Chat outgoing webhook sends a message to `POST /webhook`.
2. Rocket-Pal validates the webhook token, channel, username, and bot flag.
3. The request is acknowledged immediately and handled in the background.
4. A Redis-backed per-user lock prevents overlapping agent runs.
5. Recent conversation history is loaded and sent to Bedrock.
6. The model can call GitHub tools until it produces a final answer.
7. The answer is posted back to Rocket.Chat and appended to history.

## 🚀 Quick start

### Prerequisites

- Docker and Docker Compose
- A Rocket.Chat workspace with permission to create a bot and outgoing webhook
- An AWS Bedrock API key with access to your chosen model
- A GitHub token for repository access (a fine-grained token is recommended)

### 1. Clone and configure

```bash
git clone https://github.com/Ghost-of-Chuck-Speed/rocket-pal.git
cd rocket-pal
cp .env.example .env
```

Edit `.env` and set at least:

```dotenv
# AI
PROVIDER=bedrock
MODEL_ID=us.anthropic.claude-sonnet-4-6
AWS_REGION=us-east-1
AWS_BEARER_TOKEN=your-bedrock-api-key

# Rocket.Chat
ROCKETCHAT_URL=https://chat.example.com
ROCKETCHAT_BOT_TOKEN=your-bot-token
ROCKETCHAT_BOT_USER_ID=your-bot-user-id
ROCKETCHAT_WEBHOOK_TOKEN=a-long-random-shared-secret

# Access control
ALLOWED_CHANNEL_ID=your-channel-id
ALLOWED_USERNAMES=alice,bob

# GitHub
GITHUB_TOKEN=your-github-token
# Empty means all GitHub writes are disabled:
GITHUB_WRITE_REPOS=
```

> [!IMPORTANT]
> `.env` contains credentials. Keep it out of version control (the included
> `.gitignore` already does this), and use a secret manager when deploying.

### 2. Start the stack

```bash
docker compose up --build -d
```

Check that the service is healthy:

```bash
curl http://localhost:8000/healthz
# {"status":"ok"}
```

The API listens on port `8000`; Redis is exposed locally on `6379` by the Compose
file. The application container receives `REDIS_URL=redis://redis:6379/0`
automatically.

### 3. Connect Rocket.Chat

1. Create a bot user and copy its user ID and token into `.env`.
2. Create an **outgoing webhook** for the channel you want Rocket-Pal to use.
3. Point the webhook at your public service URL:

   ```text
   https://rocket-pal.example.com/webhook
   ```

4. Set the webhook token to the same value as `ROCKETCHAT_WEBHOOK_TOKEN`.
5. Set `ALLOWED_CHANNEL_ID` to the Rocket.Chat channel `_id` (not necessarily
   its display name), then restart the service.
6. Send a message as an allowlisted user and watch for the reply.

> [!TIP]
> `/webhook` intentionally ignores bot messages, unapproved channels, and
> unapproved users. A valid request returns `{"status":"queued"}` before the
> agent finishes its work.

## ⚙️ Configuration

The most important settings are below. [`.env.example`](.env.example) is the
complete reference, including Bedrock retry and timeout tuning.

| Variable | Purpose | Default |
|---|---|---|
| `PROVIDER` | AI provider. **Bedrock is currently the implemented provider.** | `bedrock` |
| `MODEL_ID` | Bedrock model or cross-region inference profile ID | Set in `.env.example` |
| `AWS_REGION` | Bedrock runtime region | `us-east-1` |
| `AWS_BEARER_TOKEN` | Bedrock API key used as the bearer token | Required |
| `ROCKETCHAT_URL` | Base URL for the Rocket.Chat REST API | Environment-specific |
| `ROCKETCHAT_BOT_TOKEN` | Bot token used to post replies | Required |
| `ROCKETCHAT_BOT_USER_ID` | Bot user ID used with the token | Required |
| `ROCKETCHAT_WEBHOOK_TOKEN` | Shared secret validated on every webhook | Required |
| `ALLOWED_CHANNEL_ID` | Comma-separated Rocket.Chat channel IDs allowed to use the bot | Empty |
| `ALLOWED_USERNAMES` | Comma-separated Rocket.Chat usernames allowed to use the bot | Empty |
| `REDIS_URL` | Redis connection URL | `redis://redis:6379/0` |
| `HISTORY_MAX_PAIRS` | Maximum user/assistant pairs retained per user and channel | `10` |
| `HISTORY_TTL_SECONDS` | Sliding history expiration, refreshed on writes | `86400` |
| `AGENT_TOTAL_TIMEOUT_SECONDS` | Wall-clock budget for one complete agent run | `300` |
| `GITHUB_TOKEN` | Token used for GitHub reads and writes | Optional for reads; required for GitHub features |
| `GITHUB_WRITE_REPOS` | Comma-separated `owner/repo` write allowlist | Empty — **writes disabled** |

<details>
<summary><strong>Advanced Bedrock resilience settings</strong></summary>

| Variable | Purpose | Default |
|---|---|---|
| `BEDROCK_REQUEST_TIMEOUT_SECONDS` | Timeout for each Converse request | `120` |
| `BEDROCK_MAX_RETRIES` | Retries after the initial request | `2` |
| `BEDROCK_RETRY_BASE_SECONDS` | Base delay for exponential backoff | `1` |
| `BEDROCK_RETRY_MAX_SECONDS` | Upper bound for retry delay, including `Retry-After` | `8` |

Transient transport errors, HTTP 408/429 responses, and 5xx responses are retried
with bounded backoff. Authentication and configuration errors are reported
without pointless retries.

</details>

## 🔐 Security model

Rocket-Pal assumes the model can make mistakes. Guardrails live in application
code, not just in the prompt.

### Request access

- Webhook tokens are compared using a constant-time comparison.
- Only explicitly allowlisted channel IDs and usernames are processed.
- Messages marked as bot messages are ignored.
- An empty webhook-token setting rejects all requests.

### GitHub writes

- Writes are disabled unless `GITHUB_WRITE_REPOS` contains the target repository.
- Every write requires a `rocket-pal/` feature branch.
- Direct writes to `main`, `master`, and branches reported as protected are rejected.
- Branch names are validated before use.
- The agent has no force-push, branch-deletion, or merge tool.
- Pull requests always come from a feature branch and leave the final review and
  merge decision to humans.

> [!WARNING]
> `GITHUB_WRITE_REPOS` limits **writes only**; it does not restrict reads. Scope
> the GitHub token itself to the repositories Rocket-Pal should be able to see.
> A timeout also cannot undo a GitHub operation that already completed, so check
> the repository before retrying a request that timed out.

### Conversation isolation

- History is scoped by both user ID and channel ID.
- A per-user Redis lock prevents two agent runs from racing each other.
- Lock ownership tokens and atomic Lua scripts prevent one request from
  releasing or renewing another request's lock.

## 🔌 HTTP API

| Method | Path | Description |
|---|---|---|
| `GET` | `/healthz` | Returns `{"status":"ok"}` for health checks |
| `POST` | `/webhook` | Validates and queues a Rocket.Chat outgoing-webhook payload |

Interactive API docs are disabled by default (`docs_url=None`,
`redoc_url=None`) to keep the public surface small.

## 🐳 Container image

The included [GitHub Actions workflow](.github/workflows/docker-publish.yml)
builds and pushes a multi-architecture image for:

```text
linux/amd64
linux/arm64
```

It runs on pushes to `main`, version tags matching `v*`, and manual dispatches.
Images are tagged with branch/commit information, semantic versions for release
tags, and `latest` for the default branch and version releases.

To enable publishing in your fork, add these repository secrets:

| Secret | Value |
|---|---|
| `DOCKERHUB_USERNAME` | Docker Hub username or organization; also used as the image namespace |
| `DOCKERHUB_TOKEN` | Docker Hub access token with read/write access |

The published image name is:

```text
<dockerhub-username>/rocket-pal
```

## 🧑‍💻 Development

### Run locally

You need Python 3.12+ and Redis.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'

# Start only Redis from the Compose file:
docker compose up -d redis

# In .env, use redis://localhost:6379/0 for local development.
uvicorn app.main:app --reload
```

### Test, lint, and type-check

```bash
python -m pytest
python -m ruff check .
python -m mypy app
```

Pytest is configured with coverage reporting for the `app` package. The test
suite covers webhook authorization, history scoping, lock behavior, Bedrock
responses and retries, and GitHub write safety.

### Project layout

```text
app/
├── main.py                 # FastAPI endpoints and background request handling
├── config.py               # Environment-driven settings
├── history.py              # Redis-backed conversation history
├── lock.py                 # Per-user locks with renewal and ownership tokens
├── rocketchat.py           # Rocket.Chat response client
├── models.py               # Webhook and history models
└── agent/
    ├── runner.py           # Provider selection
    ├── bedrock_converse.py # Converse agent loop, tool calls, and retries
    └── tools/github.py     # Guarded GitHub read/write tools
tests/                      # Unit and integration-style tests with mocked services
```

## 🧭 Current scope

Rocket-Pal is young (`0.1.0`) and intentionally focused:

- **AWS Bedrock** is the implemented inference provider. Anthropic settings are
  present in configuration, but direct Anthropic execution is not implemented yet.
- GitHub operations use a token-backed API client; this is not a GitHub App yet.
- The agent can inspect and modify files through GitHub tools, but it does not
  clone repositories, execute arbitrary code, or run your test suite.
- Long-running work is protected by deadlines, while transient Bedrock failures
  receive bounded retries.

## 🤝 Contributing

Contributions are welcome. Keep pull requests focused, add tests for behavioral
changes, and run the test, lint, and type-check commands before opening a PR.

For larger changes, open an issue first so the design can be discussed before
implementation.

---

<div align="center">

**Rocket-Pal: less context-switching, more shipping.** 🚀

</div>