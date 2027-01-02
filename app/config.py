from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # ── AI provider ───────────────────────────────────────────────────────────────
    provider: Literal["anthropic", "bedrock"] = "bedrock"
    # Set in ConfigMap / env — cluster admins control this, not end users.
    # Bedrock model IDs e.g. "anthropic.claude-3-5-sonnet-20241022-v2:0"
    # Anthropic model IDs e.g. "claude-3-5-sonnet-20241022"
    model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"

    # ── AWS ───────────────────────────────────────────────────────────────────────
    aws_region: str = "us-east-1"
    # Bedrock API key (Bearer token) — service-scoped, stored in K8s Secret
    aws_bearer_token: str = ""

    # ── Anthropic direct (provider=anthropic only) ────────────────────────────────
    anthropic_api_key: str = ""

    # ── Rocket.Chat ───────────────────────────────────────────────────────────────
    rocketchat_url: str = "http://rocketchat-rocketchat.rocketchat.svc.cluster.local:3000"
    rocketchat_bot_token: str = ""
    rocketchat_bot_user_id: str = ""
    # Comma-separated channel _ids the bot is allowed to respond in
    allowed_channel_id: str = ""
    # Comma-separated list of RC usernames allowed to use the bot
    allowed_usernames: str = ""
    # Outgoing webhook token RC sends with every request — validate this
    rocketchat_webhook_token: str = ""

    # ── Redis ─────────────────────────────────────────────────────────────────────
    redis_url: str = "redis://redis:6379/0"

    # ── Conversation history ──────────────────────────────────────────────────────
    # Max user+assistant message pairs kept per user; oldest dropped beyond this
    history_max_pairs: int = 10
    # Redis TTL for history (seconds) — default 24 h
    history_ttl_seconds: int = 86400

    # ── Agent loop ────────────────────────────────────────────────────────────────
    # Max tool-call iterations before the agent gives up
    agent_max_iterations: int = 25
    # Wall-clock deadline for the complete agent run, including tool calls
    agent_total_timeout_seconds: float = 300.0

    # ── Bedrock HTTP resilience ───────────────────────────────────────────────────
    # Retries are in addition to the initial request.
    bedrock_request_timeout_seconds: float = 120.0
    bedrock_max_retries: int = 2
    bedrock_retry_base_seconds: float = 1.0
    bedrock_retry_max_seconds: float = 8.0

    # ── GitHub ────────────────────────────────────────────────────────────────────
    github_token: str = ""
    # Comma-separated owner/repo allowlist for branch, commit, and PR writes.
    # Empty means all write operations are disabled.
    github_write_repos: str = ""

    @field_validator("allowed_usernames", mode="before")
    @classmethod
    def _strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @property
    def allowed_usernames_list(self) -> list[str]:
        return [u.strip() for u in self.allowed_usernames.split(",") if u.strip()]

    @property
    def allowed_channel_ids_list(self) -> list[str]:
        return [c.strip() for c in self.allowed_channel_id.split(",") if c.strip()]

    @property
    def github_write_repos_list(self) -> list[str]:
        return [repo.strip() for repo in self.github_write_repos.split(",") if repo.strip()]


settings = Settings()
