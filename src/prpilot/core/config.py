"""Configuration settings for PR-Pilot based on pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULT_SECRET = "change-me-in-production-session-secret-32-chars"

LLMProviderName = Literal["anthropic", "openai_compatible", "scripted"]


class Settings(BaseSettings):
    """PR-Pilot system configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="PRPILOT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # A blank variable (e.g. copied from .env.example) means "not set".
        env_ignore_empty=True,
    )

    # Core environment
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    log_json: bool = False

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/prpilot"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30

    # Paths
    workspaces_root: Path = Path("/tmp/prpilot/workspaces")
    artifacts_root: Path = Path("/tmp/prpilot/artifacts")

    # API / web
    api_prefix: str = "/api/v1"
    public_base_url: str = "http://localhost:8080"
    session_secret: SecretStr = SecretStr(INSECURE_DEFAULT_SECRET)
    session_ttl_hours: int = 12
    # Fernet key (urlsafe base64, 32 bytes) for encrypting GitHub user tokens at rest.
    # When unset, a key is derived from session_secret (acceptable for development only).
    token_encryption_key: SecretStr | None = None
    max_request_bytes: int = 30 * 1024 * 1024
    review_rate_limit_per_hour: int = 60
    cors_origins: list[str] = []

    # Agent Limits & Budgets (experimental issue agent)
    enable_issue_agent: bool = False
    max_iterations: int = 3
    run_token_budget: int = 200_000
    run_cost_budget_usd: float = 2.0
    run_wallclock_seconds: int = 2700

    # GitHub App
    github_api_url: str = "https://api.github.com"
    github_web_url: str = "https://github.com"
    github_app_id: str | None = None
    github_app_slug: str | None = None
    github_app_private_key_path: str | None = None
    github_app_private_key: SecretStr | None = None
    github_webhook_secret: SecretStr | None = None
    github_oauth_client_id: str | None = None
    github_oauth_client_secret: SecretStr | None = None
    # GitHub logins that become PR-Pilot administrators when they sign in.
    admin_github_logins: list[str] = []

    # LLM
    llm_provider: LLMProviderName = "anthropic"
    llm_model: str = "claude-opus-5-5"
    # Optional separate (e.g. cheaper) model for the verification pass. Defaults to llm_model.
    llm_verify_model: str | None = None
    # Optional model (same provider) used only while the main one is overloaded or rate limited.
    llm_fallback_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = "medium"
    llm_timeout_seconds: float = 300.0
    llm_max_output_tokens: int = 16000
    llm_max_concurrency: int = 4
    llm_refusal_fallback: bool = True
    # How OpenAI-compatible servers are asked for JSON: json_schema | json_object | none
    llm_json_mode: Literal["json_schema", "json_object", "none"] = "json_schema"
    # Optional pricing used to estimate review cost (USD per million tokens).
    llm_input_cost_per_mtok: float | None = None
    llm_output_cost_per_mtok: float | None = None
    store_prompts: bool = False

    # Review engine
    review_max_files: int = 300
    review_max_file_bytes: int = 400_000
    review_chunk_token_budget: int = 24_000
    review_context_token_budget: int = 8_000
    review_token_budget: int = 600_000
    review_min_confidence: float = 0.5
    review_verify: bool = True
    # How often each batch of files is read. Later passes ask only for what was missed.
    review_passes: int = Field(default=1, ge=1, le=3)
    review_job_timeout_seconds: int = 1800

    # Worker
    worker_poll_interval_seconds: float = 1.0
    worker_lease_seconds: int = 120

    # Sandbox (issue agent only)
    sandbox_image: str = "prpilot/sandbox-python:3.12"
    sandbox_cpus: float = 1.0
    sandbox_memory: str = "1g"
    sandbox_pids: int = 256
    sandbox_exec_timeout: int = 300
    pkg_proxy_url: str | None = None

    # Policy
    policy_file: str = "config/policy.yaml"

    # Observability
    otel_exporter_otlp_endpoint: str | None = None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def github_app_configured(self) -> bool:
        return bool(
            self.github_app_id and (self.github_app_private_key or self.github_app_private_key_path)
        )

    @property
    def github_oauth_configured(self) -> bool:
        return bool(self.github_oauth_client_id and self.github_oauth_client_secret)

    def validate_runtime(self, check_docker: bool | None = None) -> None:
        """Validate required configuration depending on environment.

        Docker is only required when the experimental issue agent is enabled; the review
        product never executes repository code.
        """
        from prpilot.core.errors import ConfigurationError

        if self.is_production:
            if self.session_secret.get_secret_value() == INSECURE_DEFAULT_SECRET:
                raise ConfigurationError(
                    "Production environment requires a secure, non-default session_secret."
                )
            if len(self.session_secret.get_secret_value()) < 32:
                raise ConfigurationError("session_secret must be at least 32 characters.")
            if self.token_encryption_key is None:
                raise ConfigurationError(
                    "Production environment requires token_encryption_key (Fernet key)."
                )
            if self.llm_provider == "scripted":
                raise ConfigurationError("The scripted LLM provider is for tests only.")
            if self.github_app_id:
                if not (self.github_app_private_key_path or self.github_app_private_key):
                    raise ConfigurationError(
                        "GitHub App ID configured but no private key is configured."
                    )
                if not self.github_webhook_secret:
                    raise ConfigurationError(
                        "GitHub App ID configured but github_webhook_secret is missing."
                    )

        if check_docker is None:
            check_docker = self.enable_issue_agent
        if not check_docker:
            return

        try:
            import docker

            client = docker.from_env()
            client.ping()
            try:
                client.images.get(self.sandbox_image)
            except docker.errors.ImageNotFound:
                raise ConfigurationError(
                    f"Sandbox image '{self.sandbox_image}' not found locally. "
                    "Please build or pull it."
                )
        except ConfigurationError:
            raise
        except Exception as e:
            raise ConfigurationError(f"Docker daemon is not available: {e}")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton application settings."""
    return Settings()
