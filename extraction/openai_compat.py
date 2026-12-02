"""OpenAI-compatible chat client for schema-constrained extraction.

Melious is called with plain httpx. The OpenAI SDK retries billing
refusals, so it is not used here.
"""

import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from extraction.anthropic import ExtractionError
from extraction.prompt import build_prompt
from extraction.result import ExtractionResult, ExtractionUsage
from extraction.tool_schema import tool_input_schema

DEFAULT_BASE_URL = "https://api.melious.ai/v1"
TOOL_NAME = "record_product_data"
MAX_TOKENS = 8192
MAX_ATTEMPTS = 4
# Waits before attempts 2, 3, and 4 when the response has no Retry-After.
BACKOFF_SECONDS = (0.5, 1.0, 2.0)
MAX_RETRY_AFTER_SECONDS = 60.0
_QUOTA_HOLD = "billing_hold_creation_failed"
_CONTEXT_CODE = "context_length_exceeded"
_CONTEXT_PHRASES = (
    "context length",
    "context window",
    "maximum context",
    "context is too long",
)


class OpenAICompatClient:
    """Call one OpenAI-compatible chat model and validate its tool call."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = DEFAULT_BASE_URL,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        root = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model
        self._api_key = api_key
        self._url = f"{root}/chat/completions"
        self._owns_http = http is None
        self._http = http or httpx.Client(timeout=120.0)
        self._sleep = sleep or time.sleep

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "OpenAICompatClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def extract(
        self,
        schema: dict[str, Any],
        source_text: str,
        model_cls: type[BaseModel],
        example: tuple[str, dict[str, Any]] | None = None,
    ) -> ExtractionResult:
        """Return one validated extraction and the usage of this call."""
        try:
            input_schema = tool_input_schema(schema)
        except ValueError as exc:
            raise ExtractionError(str(exc)) from exc
        payload = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "messages": [
                {"role": "user", "content": build_prompt(schema, source_text, example)},
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": TOOL_NAME,
                        "description": (
                            "Record extracted product fields from a supplier datasheet."
                        ),
                        "parameters": input_schema,
                    },
                }
            ],
            "tool_choice": {
                "type": "function",
                "function": {"name": TOOL_NAME},
            },
            "parallel_tool_calls": False,
            "reasoning_effort": "low",
        }
        started = time.perf_counter()
        try:
            body = self._post(payload)
        except ExtractionError as exc:
            exc.latency_seconds = time.perf_counter() - started
            raise
        duration = time.perf_counter() - started
        try:
            usage = _optional_usage(body, self.model, duration)
        except ExtractionError as exc:
            exc.latency_seconds = duration
            raise
        try:
            tool_input = _tool_input(body)
        except ExtractionError as exc:
            exc.latency_seconds = duration
            exc.usage = usage
            raise
        if usage is None:
            error = ExtractionError("Melious response did not include usage.")
            error.latency_seconds = duration
            raise error
        try:
            extraction = model_cls.model_validate(tool_input)
        except ValidationError as exc:
            error = ExtractionError(
                f"Melious tool call did not match the schema: {exc}",
                kind="model",
            )
            error.latency_seconds = duration
            error.usage = usage
            raise error from exc
        return ExtractionResult(extraction=extraction, usage=usage)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        last_error: ExtractionError | None = None
        attempt = 1
        while attempt <= MAX_ATTEMPTS:
            try:
                response = self._http.post(
                    self._url,
                    headers={
                        "authorization": f"Bearer {self._api_key}",
                        "content-type": "application/json",
                    },
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                last_error = ExtractionError(
                    f"Melious request timed out: {exc}",
                    kind="api",
                )
                last_error.__cause__ = exc
                if attempt == MAX_ATTEMPTS:
                    raise last_error
                self._sleep(BACKOFF_SECONDS[attempt - 1])
                attempt += 1
                continue
            except httpx.TransportError as exc:
                last_error = ExtractionError(
                    f"Melious request failed: {exc}",
                    kind="api",
                )
                last_error.__cause__ = exc
                if attempt == MAX_ATTEMPTS:
                    raise last_error
                self._sleep(BACKOFF_SECONDS[attempt - 1])
                attempt += 1
                continue
            if response.status_code == 200:
                return _json_body(response)
            outcome = _classify(response)
            if outcome.action == "fatal":
                raise ExtractionError(outcome.message, kind="fatal")
            if outcome.action == "quota":
                raise ExtractionError(outcome.message, kind="quota")
            if outcome.action == "context":
                raise ExtractionError(outcome.message, kind="model")
            if outcome.action == "stop":
                raise ExtractionError(outcome.message, kind="api")
            last_error = ExtractionError(outcome.message, kind="api")
            if attempt >= outcome.max_attempts:
                raise last_error
            self._sleep_before_retry(response, attempt)
            attempt += 1
        assert last_error is not None
        raise last_error

    def _sleep_before_retry(self, response: httpx.Response, attempt: int) -> None:
        delay = _retry_after_delay(response)
        if delay is None:
            self._sleep(BACKOFF_SECONDS[attempt - 1])
            return
        self._sleep(max(0.0, delay))


class _Outcome:
    def __init__(self, action: str, message: str, max_attempts: int = MAX_ATTEMPTS) -> None:
        self.action = action
        self.message = message
        self.max_attempts = max_attempts


def _classify(response: httpx.Response) -> _Outcome:
    """Choose retry or a terminal kind from the error type and code."""
    message = (
        f"Melious request failed with status {response.status_code}: "
        f"{_error_detail(response)}"
    )
    error_type, code, error_text = _error_parts(response)
    status = response.status_code
    if status == 400 and _is_context(code, error_text):
        return _Outcome("context", "Melious rejected the prompt because the context is too long.")
    if status in {400, 401, 403, 404}:
        return _Outcome("fatal", message)
    if (
        status == 429
        and error_type == "billing_error"
        and code == _QUOTA_HOLD
    ):
        outcome = _Outcome("retry", message, max_attempts=2)
    elif status == 429 and error_type == "billing_error":
        return _Outcome("quota", message)
    elif status == 429 and (
        error_type == "rate_limit_exceeded" or code == "RATE_LIMIT_EXCEEDED"
    ):
        outcome = _Outcome("retry", message)
    elif status == 500:
        outcome = _Outcome("retry", message, max_attempts=2)
    elif status == 503 or 500 < status <= 599:
        outcome = _Outcome("retry", message)
    else:
        return _Outcome("fatal", message)
    delay = _retry_after_delay(response)
    if delay is not None and delay > MAX_RETRY_AFTER_SECONDS:
        return _Outcome(
            "stop",
            f"{message} Retry-After of {delay:g} seconds exceeds {int(MAX_RETRY_AFTER_SECONDS)}.",
        )
    return outcome


def _is_context(code: str | None, message: str) -> bool:
    if code == _CONTEXT_CODE:
        return True
    folded = message.casefold()
    return any(phrase in folded for phrase in _CONTEXT_PHRASES)


def _retry_after_delay(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        parsed = parsedate_to_datetime(text)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (parsed - datetime.now(timezone.utc)).total_seconds()


def _json_body(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except json.JSONDecodeError as exc:
        raise ExtractionError("Melious response was not JSON.", kind="model") from exc
    if not isinstance(body, dict):
        raise ExtractionError("Melious response was not an object.", kind="model")
    return body


def _optional_usage(
    body: dict[str, Any],
    fallback_model: str,
    duration: float,
) -> ExtractionUsage | None:
    if "usage" not in body or body["usage"] is None:
        return None
    return _usage(body, fallback_model, duration)


def _usage(body: dict[str, Any], fallback_model: str, duration: float) -> ExtractionUsage:
    usage = body.get("usage")
    if not isinstance(usage, dict):
        raise ExtractionError("Melious response did not include usage.", kind="model")
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        model = fallback_model
    return ExtractionUsage(
        model=model,
        input_tokens=_token_count(usage, "prompt_tokens"),
        output_tokens=_token_count(usage, "completion_tokens"),
        duration_seconds=duration,
        thinking_tokens=_reasoning_tokens(usage),
        billed_eur=_billed_eur(body),
    )


def _reasoning_tokens(usage: dict[str, Any]) -> int:
    """Reasoning tokens are already inside completion_tokens."""
    details = usage.get("completion_tokens_details")
    if details is None:
        return 0
    if not isinstance(details, dict) or "reasoning_tokens" not in details:
        return 0
    return _token_count(details, "reasoning_tokens")


def _billed_eur(body: dict[str, Any]) -> Decimal | None:
    billing = body.get("billing_cost")
    if not isinstance(billing, dict) or "credits" not in billing:
        return None
    raw = billing.get("credits")
    if isinstance(raw, bool) or not isinstance(raw, str):
        raise ExtractionError(
            "Melious billing_cost.credits is not a decimal string.",
            kind="model",
        )
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise ExtractionError(
            "Melious billing_cost.credits is not a decimal string.",
            kind="model",
        ) from exc


def _token_count(usage: dict[str, Any], key: str) -> int:
    value = usage.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ExtractionError(f"Melious response did not include {key}.", kind="model")
    return value


def _tool_input(payload: dict[str, Any]) -> dict[str, Any]:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ExtractionError("Melious response did not include a choice.", kind="model")
    choice = choices[0]
    if choice.get("finish_reason") == "length":
        raise ExtractionError(
            "Melious response hit max_tokens (finish_reason length).",
            kind="model",
        )
    message = choice.get("message")
    if not isinstance(message, dict):
        raise ExtractionError("Melious response did not include a message.", kind="model")
    tool_calls = message.get("tool_calls")
    if not isinstance(tool_calls, list):
        raise ExtractionError("Melious response did not call record_product_data.", kind="model")
    for call in tool_calls:
        if not isinstance(call, dict):
            continue
        function = call.get("function")
        if not isinstance(function, dict) or function.get("name") != TOOL_NAME:
            continue
        return _arguments(function.get("arguments"))
    raise ExtractionError("Melious response did not call record_product_data.", kind="model")


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ExtractionError(
                "Melious tool call arguments were not valid JSON.",
                kind="model",
            ) from exc
    elif isinstance(raw, dict):
        parsed = raw
    else:
        raise ExtractionError("Melious tool call arguments were not an object.", kind="model")
    if not isinstance(parsed, dict):
        raise ExtractionError("Melious tool call arguments were not an object.", kind="model")
    return parsed


def _error_parts(response: httpx.Response) -> tuple[str | None, str | None, str]:
    try:
        body = response.json()
    except json.JSONDecodeError:
        return None, None, ""
    if not isinstance(body, dict):
        return None, None, ""
    error = body.get("error")
    if isinstance(error, dict):
        error_type = error.get("type")
        code = error.get("code")
        message = error.get("message")
        return (
            error_type if isinstance(error_type, str) else None,
            code if isinstance(code, str) else None,
            message if isinstance(message, str) else "",
        )
    code = body.get("code")
    message = body.get("message")
    return (
        None,
        code if isinstance(code, str) else None,
        message if isinstance(message, str) else "",
    )


def _error_detail(response: httpx.Response) -> str:
    detail = response.text.strip().replace("\n", " ")
    if len(detail) > 500:
        return detail[:500] + "..."
    return detail
