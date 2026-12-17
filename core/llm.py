"""The only file that talks to an LLM.

generate() always returns a validated object. If there is no API key, the provider fails, or the output
never validates, the caller's rule-based fallback is used, so the application keeps working.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from core.config import settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

MAX_VALIDATION_TRIES = 3
RETRY_DELAYS = (2.0, 6.0)  # seconds before the second and third try when Gemini is busy
COOLDOWN_SECONDS = 60
RULES = "Rules"
_down_until = 0.0  # after a provider failure, skip the LLM briefly instead of waiting on every message
last_error: str = ""


class LLMError(RuntimeError):
    """Provider unavailable, refused, or returned nothing usable."""


def _call_gemini(schema: type[BaseModel], system: str, user: str) -> str:
    """Interactions API, as recommended in the Gemini docs. Busy and rate-limit errors are retried, then raised."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_key, http_options=types.HttpOptions(
        base_url=settings.llm_base_url or None, retry_options=types.HttpRetryOptions(attempts=1)))
    for delay in (*RETRY_DELAYS, None):
        try:
            result = client.interactions.create(
                model=settings.gemini_model, input=user, system_instruction=system, store=False, timeout=settings.llm_timeout,
                generation_config={"thinking_level": "low"},
                response_format={"type": "text", "mime_type": "application/json", "schema": schema.model_json_schema()})
            if not result.output_text:
                raise LLMError("Gemini returned no text")
            return result.output_text
        except LLMError:
            raise
        except Exception as exc:
            # This API has its own error classes, which are private in the SDK, so the status code is read instead.
            code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
            no_connection = code is None and re.search("Connection|Timeout", type(exc).__name__)
            if not (no_connection or code in (408, 429, 500, 502, 503, 504)) or delay is None:
                raise LLMError({429: "Gemini rate limit reached", 400: "Gemini rejected the request (check the API key)",
                                401: "Gemini API key was rejected", 403: "Gemini API key was rejected",
                                404: f"Gemini model {settings.gemini_model} was not found"}
                               .get(code, f"Gemini error {code or type(exc).__name__}")) from exc
            log.info("Gemini answered %s, trying again in %s s", code or "nothing", delay)
            time.sleep(delay)
    raise LLMError("Gemini did not answer")


def _call_anthropic(schema: type[BaseModel], system: str, user: str) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.llm_api_key, base_url=settings.llm_base_url or None,
                                 timeout=settings.llm_timeout, max_retries=1)
    output_config: dict = {"format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}}
    if settings.llm_effort:
        output_config["effort"] = settings.llm_effort
    try:
        response = client.messages.create(model=settings.llm_model, max_tokens=16000, system=system,
                                          output_config=output_config,
                                          messages=[{"role": "user", "content": user}])
    except anthropic.AuthenticationError as exc:
        raise LLMError("API key was rejected") from exc
    except anthropic.RateLimitError as exc:
        raise LLMError("rate limited") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError("could not reach the API") from exc
    if response.stop_reason in ("refusal", "max_tokens"):
        raise LLMError(f"model stopped early: {response.stop_reason}")
    return "".join(block.text for block in response.content if block.type == "text")


def _call_openai(schema: type[BaseModel], system: str, user: str) -> str:
    import openai

    client = openai.OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url or None,
                           timeout=settings.llm_timeout, max_retries=1)
    system += "\n\nReply with one JSON object matching this JSON schema:\n" + json.dumps(schema.model_json_schema())
    try:
        response = client.chat.completions.create(
            model=settings.llm_model, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    except openai.OpenAIError as exc:
        raise LLMError(str(exc)) from exc
    return response.choices[0].message.content or ""


def _call_provider(schema: type[BaseModel], system: str, user: str) -> str:
    providers = {"gemini": _call_gemini, "anthropic": _call_anthropic, "openai": _call_openai}
    if settings.provider not in providers:
        raise LLMError(f"unknown LLM_PROVIDER '{settings.provider}'")
    return providers[settings.provider](schema, system, user)


def _parse(schema: type[T], text: str) -> T:
    """Validate JSON, tolerating a Markdown fence around it."""
    return schema.model_validate_json(re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip()).strip())


def available() -> bool:
    """True when the next call will go to the AI."""
    return not settings.mock_mode and time.monotonic() >= _down_until


def generate(schema: type[T], system: str, user: str, fallback: Callable[[], T]) -> tuple[T, str]:
    """Return (validated result, mode label shown in the UI)."""
    global _down_until, last_error
    if settings.mock_mode:
        return fallback(), RULES
    if time.monotonic() < _down_until:
        return fallback(), RULES
    prompt = user
    for attempt in range(1, MAX_VALIDATION_TRIES + 1):
        try:
            result = _parse(schema, _call_provider(schema, system, prompt))
            last_error = ""
            return result, settings.ai_name
        except ValidationError as exc:
            last_error = f"invalid output: {exc.error_count()} validation error(s)"
            log.warning("LLM output failed validation (try %d/%d): %s", attempt, MAX_VALIDATION_TRIES, last_error)
            prompt = f"{user}\n\nYour previous reply was rejected:\n{exc}\nReturn corrected JSON only."
        except Exception as exc:  # any provider problem must degrade to rules, never lose a message
            last_error = str(exc)
            _down_until = time.monotonic() + COOLDOWN_SECONDS
            log.warning("LLM call failed, using rules: %s", exc)
            break
    return fallback(), RULES
