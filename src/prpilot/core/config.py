"""Configuration settings for PR-Pilot based on pydantic-settings."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """PR-Pilot system configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="PRPILOT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core environment
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/prpilot"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30

    # Paths
    workspaces_root: Path = Path("/tmp/prpilot/workspaces")
    artifacts_root: Path = Path("/tmp/prpilot/artifacts")

    # API
    api_prefix: str = "/api/v1"
    session_secret: SecretStr = SecretStr("change-me-in-production-session-secret-32-chars")

    # Agent Limits & Budgets
    max_iterations: int = 3
    run_token_budget: int = 200_000
    run_cost_budget_usd: float = 2.0
    run_wallclock_seconds: int = 2700

    # GitHub (Optional in Phase 2)
    github_app_id: str | None = None
    github_app_private_key_path: str | None = None
    github_webhook_secret: SecretStr | None = None
    github_oauth_client_id: str | None = None
    github_oauth_client_secret: SecretStr | None = None

    # LLM (Optional in Phase 2)
    llm_provider: str = "fake"
    llm_model: str = "fake-model"
    llm_api_key: SecretStr | None = None
    store_prompts: bool = False

    # Sandbox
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

    def validate_runtime(self) -> None:
        """Validate required configuration depending on environment."""
        from prpilot.core.errors import ConfigurationError

        if self.environment == "production":
            insecure_default = "change-me-in-production-session-secret-32-chars"
            if self.session_secret.get_secret_value() == insecure_default:
                raise ConfigurationError(
                    "Production environment requires a secure, non-default session_secret."
                )
            if self.llm_provider != "fake" and not self.llm_api_key:
                raise ConfigurationError(
                    f"LLM provider '{self.llm_provider}' requires llm_api_key."
                )
            if self.github_app_id:
                if not self.github_app_private_key_path:
                    raise ConfigurationError(
                        "GitHub App ID configured but github_app_private_key_path is missing."
                    )
                if not self.github_webhook_secret:
                    raise ConfigurationError(
                        "GitHub App ID configured but github_webhook_secret is missing."
                    )

        try:
            import docker

            client = docker.from_env()
            client.ping()
            # Verify sandbox image exists locally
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
