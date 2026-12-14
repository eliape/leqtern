"""Picking the way to reach Claude from LLM_MODE in backend/.env."""

from functools import cache

from ..config import Settings
from .base import LLM

LLM_MODES = ("api", "subscription")


@cache
def _api(api_key: str, code_execution: bool) -> LLM:
    import anthropic

    from .api import ApiLLM

    # One client per key, so questions reuse its connections instead of opening new ones.
    return ApiLLM(anthropic.AsyncAnthropic(api_key=api_key), code_execution=code_execution)


@cache
def _subscription() -> LLM:
    from .subscription import SubscriptionLLM

    return SubscriptionLLM()


def make_llm(settings: Settings) -> LLM | None:
    """The way in LLM_MODE names, or None when it can't be used (no API key in api mode)."""
    if settings.llm_mode == "subscription":
        return _subscription()
    if not settings.anthropic_api_key:
        return None
    return _api(settings.anthropic_api_key, settings.code_execution)
