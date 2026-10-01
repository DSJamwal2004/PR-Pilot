"""Security utilities for GitHub webhook verification and credential protection."""

import hashlib
import hmac


def verify_webhook_signature(
    payload_bytes: bytes,
    secret: str,
    signature_header: str | None,
) -> bool:
    """Verify GitHub webhook payload signature against the configured secret.

    Uses constant-time comparison (hmac.compare_digest) to prevent timing attacks.
    GitHub computes HMAC-SHA256 of the raw body payload with the webhook secret.

    Args:
        payload_bytes: The exact raw bytes of the incoming HTTP request body.
        secret: The configured webhook secret.
        signature_header: The value of the 'X-Hub-Signature-256' header.

    Returns:
        True if the signature is valid, False otherwise.
    """
    if not signature_header or not secret:
        return False

    if not signature_header.startswith("sha256="):
        return False

    expected_signature = (
        "sha256="
        + hmac.new(
            key=secret.encode("utf-8"),
            msg=payload_bytes,
            digestmod=hashlib.sha256,
        ).hexdigest()
    )

    return hmac.compare_digest(expected_signature, signature_header)
