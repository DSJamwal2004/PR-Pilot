"""Domain exception hierarchy for PR-Pilot."""

from typing import Any


class PRPilotError(Exception):
    """Base class for all PR-Pilot exceptions."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class EntityNotFoundError(PRPilotError):
    """Raised when an expected entity does not exist in persistence."""

    def __init__(self, entity_name: str, identifier: Any) -> None:
        super().__init__(
            f"{entity_name} with identifier '{identifier}' was not found.",
            {"entity_name": entity_name, "identifier": str(identifier)},
        )


class ConflictError(PRPilotError):
    """Raised when an operation conflicts with existing entity state."""


class ValidationError(PRPilotError):
    """Raised when domain validation fails."""


class InvalidStateTransitionError(PRPilotError):
    """Raised when attempting an illegal state or status transition."""


class DatabaseError(PRPilotError):
    """Raised when an underlying persistence operation fails unexpectedly."""


class ConfigurationError(PRPilotError):
    """Raised when application configuration is invalid or missing required values."""


# =============================================================================
# GitHub Integration Errors
# =============================================================================


class GitHubError(PRPilotError):
    """Base class for GitHub integration errors."""


class GitHubAuthError(GitHubError):
    """Raised when GitHub App authentication or token acquisition fails."""


class GitHubWebhookError(GitHubError):
    """Raised when webhook validation or processing fails."""


class GitHubRateLimitError(GitHubError):
    """Raised when GitHub API rate limits are exceeded."""


class RepositoryNotFoundError(GitHubError):
    """Raised when a specified repository cannot be found on GitHub or is inaccessible."""


# =============================================================================
# Git & Workspace Errors
# =============================================================================


class GitError(PRPilotError):
    """Base class for Git operations errors."""


class GitCloneError(GitError):
    """Raised when cloning a repository fails."""


class GitCheckoutError(GitError):
    """Raised when checking out a specific ref or SHA fails."""


class GitTimeoutError(GitError):
    """Raised when a Git command exceeds its execution timeout."""


class RepositoryTooLargeError(GitError):
    """Raised when a repository size exceeds maximum allowable threshold."""


class WorkspaceError(PRPilotError):
    """Raised when workspace creation, access, or cleanup fails."""


# =============================================================================
# LLM Integration Errors
# =============================================================================


class LLMError(PRPilotError):
    """Base class for LLM gateway errors."""


class LLMTimeoutError(LLMError):
    """Raised when an LLM provider times out."""


class LLMRateLimitError(LLMError):
    """Raised when an LLM provider returns a rate limit."""


class LLMUnavailableError(LLMError):
    """Raised when the provider is overloaded, failing (5xx) or unreachable."""


# Worth retrying later: nothing is wrong with the request or the configuration.
TRANSIENT_LLM_ERRORS = (LLMRateLimitError, LLMTimeoutError, LLMUnavailableError)


class LLMStructuredOutputError(LLMError):
    """Raised when the LLM returns output that cannot be parsed into the required schema."""


class LLMRefusalError(LLMError):
    """Raised when the model declines the request (stop_reason == refusal)."""


# =============================================================================
# Auth & Review Errors
# =============================================================================


class AuthenticationRequiredError(PRPilotError):
    """Raised when a request lacks valid credentials."""


class PermissionDeniedError(PRPilotError):
    """Raised when an authenticated principal may not access a resource."""


class RateLimitExceededError(PRPilotError):
    """Raised when a principal exceeds an application rate limit."""


class ReviewError(PRPilotError):
    """Raised when a review cannot be produced."""


class PublishError(PRPilotError):
    """Raised when a review cannot be published to GitHub."""
