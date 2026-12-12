"""
How the backend reaches Claude. The rest of the app talks to an `LLM` and never to a
particular service, so the way in can be switched with LLM_MODE in backend/.env:

- "api" (the default): the Claude API with ANTHROPIC_API_KEY, billed per token.
- "subscription": Claude Code (the Claude Agent SDK) signed in with your own Claude plan,
  which counts against the plan's limits instead. See subscription.py for what it can't do.

Requests are written in the Messages API's shape (system blocks, messages, content blocks);
a mode that reaches Claude another way translates them.
"""

from .base import (
    LLM,
    Event,
    LLMAuthError,
    LLMBadRequest,
    LLMError,
    LLMRateLimit,
    LLMUnavailable,
    Round,
    Tool,
    ToolReply,
    ToolRun,
)
from .setup import LLM_MODES, make_llm

__all__ = [
    "LLM",
    "LLM_MODES",
    "Event",
    "LLMAuthError",
    "LLMBadRequest",
    "LLMError",
    "LLMRateLimit",
    "LLMUnavailable",
    "Round",
    "Tool",
    "ToolReply",
    "ToolRun",
    "make_llm",
]
