"""The one Anthropic client; get it from `anthropic_client()`."""

from __future__ import annotations

import os
from functools import cache

import anthropic
import structlog

logger = structlog.get_logger(__name__)

API_KEY_ENV = "CLAUDE_API_KEY"

# Single place to change which model generates commentary.
MODEL = "claude-sonnet-5-5"


def commentary_available() -> bool:
    """True if a Claude API key is configured on this server."""
    return bool(os.environ.get(API_KEY_ENV))


@cache
def anthropic_client() -> anthropic.Anthropic:
    """Process-wide Anthropic client; reused for the life of the process."""
    logger.info("Building Anthropic client")
    return anthropic.Anthropic(api_key=os.environ[API_KEY_ENV])
