"""Builds the three LLM adapters from settings: which model each agent uses, and how it's called.

Changing provider is a settings change (``SAZON_LLM_MODEL=openai:…``). Provider-specific
settings are only added for that provider. On Anthropic, effort is ``low`` for the per-turn
calls (latency matters, and the domain does the reasoning) and the fixed instructions are
cached; the summary isn't latency-sensitive and gets ``medium``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.anthropic import AnthropicModelSettings
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.settings import ModelSettings

from sazon.platform.settings import Settings, export_provider_keys
from sazon.screening.adapters.outbound.llm.extractor import LlmMessageExtractor
from sazon.screening.adapters.outbound.llm.reply_writer import LlmReplyWriter
from sazon.screening.adapters.outbound.llm.summariser import LlmScreeningSummariser

# Includes thinking, which counts towards max_tokens; effort keeps actual use far lower.
MAX_TOKENS = 8000


@dataclass(frozen=True, slots=True)
class LlmAdapters:
    extractor: LlmMessageExtractor
    reply_writer: LlmReplyWriter
    summariser: LlmScreeningSummariser


type AgentRole = Literal["extraction", "reply", "summary"]


def build_llm_adapters(
    settings: Settings, *, wrap: Callable[[AgentRole, Model], Model] | None = None
) -> LlmAdapters:
    """``wrap`` lets a caller decorate each agent's model, e.g. the evals meter usage and cost."""
    export_provider_keys(settings)

    def model(override: str | None, role: AgentRole) -> Model:
        built = build_model(override or settings.llm_model, settings.llm_fallback_model)
        return wrap(role, built) if wrap else built

    def tuned(override: str | None, effort: Literal["low", "medium"]) -> ModelSettings:
        return model_settings(
            override or settings.llm_model, effort=effort, timeout=settings.llm_timeout_seconds
        )

    extraction, reply, summary = (
        settings.llm_extraction_model,
        settings.llm_reply_model,
        settings.llm_summary_model,
    )
    return LlmAdapters(
        extractor=LlmMessageExtractor(
            model(extraction, "extraction"), settings=tuned(extraction, "low")
        ),
        reply_writer=LlmReplyWriter(model(reply, "reply"), settings=tuned(reply, "low")),
        summariser=LlmScreeningSummariser(
            model(summary, "summary"), settings=tuned(summary, "medium")
        ),
    )


def build_model(name: str, fallback: str | None = None) -> Model:
    primary = infer_model(name)
    return FallbackModel(primary, infer_model(fallback)) if fallback else primary


def model_settings(name: str, *, effort: Literal["low", "medium"], timeout: float) -> ModelSettings:
    if name.startswith("anthropic:"):
        return AnthropicModelSettings(
            max_tokens=MAX_TOKENS,
            timeout=timeout,
            anthropic_effort=effort,
            anthropic_cache_instructions=True,
        )
    return ModelSettings(max_tokens=MAX_TOKENS, timeout=timeout)
