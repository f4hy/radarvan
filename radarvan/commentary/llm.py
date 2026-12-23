"""Provider dispatch, retries and logging for every LLM blurb."""
# COMMENTARY_PROVIDER picks "anthropic" or "gemini"; the prompt is the same.

from __future__ import annotations

import os
import time
from typing import NamedTuple

import structlog
from opentelemetry import trace

from ..notify import notify
from . import gemini_client

# The anthropic SDK costs ~23 MB resident just to import, so it is imported
# only on the anthropic branches below - never while gemini is the provider.

logger = structlog.get_logger(__name__)
tracer = trace.get_tracer(__name__)

PROVIDER_ENV = "COMMENTARY_PROVIDER"
# Evaluating Gemini vs Claude for commentary quality/cost - Gemini default
# for now. Override per-process with COMMENTARY_PROVIDER=anthropic.
DEFAULT_PROVIDER = "gemini"

# Covers thinking plus text. Too small a budget is all spent thinking and returns no
# text. Streamed, because the SDK times out large non-streaming requests.
MAX_TOKENS = 16000


class Prompt(NamedTuple):
    """The exact system and user content, separate so it can be previewed for free."""

    system: str
    user_message: str


class CommentaryGenerationError(RuntimeError):
    """Raised when the LLM provider call fails or returns no text content."""


def active_provider() -> str:
    return os.environ.get(PROVIDER_ENV, DEFAULT_PROVIDER).strip().lower()


def commentary_available() -> bool:
    """True if the currently-selected provider has its API key configured."""
    if active_provider() == "anthropic":
        from . import anthropic_client

        return anthropic_client.commentary_available()
    return gemini_client.commentary_available()


def _notify_generated(
    kind: str,
    model: str,
    label: str,
    input_tokens: int | None,
    output_tokens: int | None,
    text: str,
) -> None:
    """Notify on every real LLM call."""
    notify(
        "\n".join(
            [
                f"🎙️ {kind} generated for {label} ({model})",
                f"Tokens: input={input_tokens}, output={output_tokens}",
                text,
            ]
        )
    )


def _record_usage(
    provider: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    reasoning_tokens: int | None = None,
) -> None:
    span = trace.get_current_span()
    span.set_attribute("gen_ai.provider.name", provider)
    span.set_attribute("gen_ai.request.model", model)
    if input_tokens is not None:
        span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
    if output_tokens is not None:
        span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
    if reasoning_tokens is not None:
        span.set_attribute("gen_ai.usage.reasoning.output_tokens", reasoning_tokens)


def _generate_with_anthropic(prompt: Prompt, kind: str, label: str) -> str:
    from . import anthropic_client

    start = time.monotonic()
    try:
        # fallbacks="default" lets the API retry certain refusals on another
        # model inside the same call; it is beta-only.
        with anthropic_client.anthropic_client().beta.messages.stream(
            model=anthropic_client.MODEL,
            max_tokens=MAX_TOKENS,
            thinking={"type": "adaptive"},
            output_config={"effort": "high"},
            system=prompt.system,
            messages=[{"role": "user", "content": prompt.user_message}],
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            response = stream.get_final_message()
    except Exception as e:
        logger.error(
            "llm generation failed",
            provider="anthropic",
            kind=kind,
            exc_info=e,
            duration_s=round(time.monotonic() - start, 2),
        )
        raise CommentaryGenerationError(str(e)) from e

    usage = response.usage
    _record_usage(
        "anthropic", anthropic_client.MODEL, usage.input_tokens, usage.output_tokens
    )
    logger.info(
        "llm text generated",
        provider="anthropic",
        kind=kind,
        label=label,
        model=response.model,
        duration_s=round(time.monotonic() - start, 2),
        stop_reason=response.stop_reason,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens,
    )

    # A mid-stream refusal leaves partial text behind; never publish it.
    if response.stop_reason == "refusal":
        details = response.stop_details
        category = details.category if details and details.type == "refusal" else None
        raise CommentaryGenerationError(f"model declined (category={category!r})")

    text = "".join(block.text for block in response.content if block.type == "text")
    if not text:
        # Usually max_tokens was all spent thinking; the usage logged here shows it.
        raise CommentaryGenerationError(
            f"model returned no text content (stop_reason={response.stop_reason!r}, "
            f"output_tokens={usage.output_tokens})"
        )
    _notify_generated(
        kind, response.model, label, usage.input_tokens, usage.output_tokens, text
    )
    return text


def _call_gemini(
    model: gemini_client.Model, prompt: Prompt, kind: str, label: str
) -> str:
    start = time.monotonic()
    interaction = gemini_client.gemini_client().interactions.create(
        model=model,
        system_instruction=prompt.system,
        input=prompt.user_message,
        generation_config={
            "thinking_level": "high",
            "max_output_tokens": MAX_TOKENS,
        },
    )

    usage = interaction.usage
    input_tokens = usage.total_input_tokens if usage else None
    output_tokens = usage.total_output_tokens if usage else None
    thought_tokens = usage.total_thought_tokens if usage else None
    _record_usage("gemini", model, input_tokens, output_tokens, thought_tokens)
    logger.info(
        "llm text generated",
        provider="gemini",
        kind=kind,
        label=label,
        model=model,
        duration_s=round(time.monotonic() - start, 2),
        status=interaction.status,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        thought_tokens=thought_tokens,
    )

    text = interaction.output_text
    if not text:
        raise CommentaryGenerationError(
            f"model returned no text content (status={interaction.status!r}, "
            f"output_tokens={output_tokens})"
        )
    _notify_generated(kind, model, label, input_tokens, output_tokens, text)
    return text


def _generate_with_gemini(prompt: Prompt, kind: str, label: str) -> str:
    start = time.monotonic()
    try:
        return gemini_client.call_with_fallback(
            lambda model: _call_gemini(model, prompt, kind, label),
            f"{kind} for {label}",
        )
    except Exception as e:
        logger.error(
            "llm generation failed",
            provider="gemini",
            kind=kind,
            exc_info=e,
            duration_s=round(time.monotonic() - start, 2),
        )
        raise CommentaryGenerationError(str(e)) from e


def generate(prompt: Prompt, *, kind: str, label: str) -> str:
    """Run `prompt` through the selected provider; `kind`/`label` are only logged."""
    with tracer.start_as_current_span(
        f"llm {kind}", attributes={"llm.kind": kind, "llm.label": label}
    ):
        logger.info(
            "llm generation started",
            provider=active_provider(),
            kind=kind,
            label=label,
            prompt_chars=len(prompt.system) + len(prompt.user_message),
        )
        if active_provider() == "anthropic":
            return _generate_with_anthropic(prompt, kind, label)
        return _generate_with_gemini(prompt, kind, label)
