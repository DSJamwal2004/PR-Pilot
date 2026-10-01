"""GitHub integration package for PR-Pilot."""

from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.github.security import verify_webhook_signature

__all__ = [
    "GitHubAppAuth",
    "GitHubClient",
    "verify_webhook_signature",
]
