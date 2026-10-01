"""Identifier generation utilities for PR-Pilot."""

import uuid

import uuid_utils


def generate_uuid() -> uuid.UUID:
    """Generate a UUIDv7 identifier (RFC 9562 time-ordered UUID)."""
    return uuid.UUID(str(uuid_utils.uuid7()))
