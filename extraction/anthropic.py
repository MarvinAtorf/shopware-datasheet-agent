"""Anthropic Messages API client for schema-constrained extraction."""

import json
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from extraction.prompt import build_prompt
from extraction.result import ExtractionResult, ExtractionUsage
from extraction.tool_schema import tool_input_schema

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"
TOOL_NAME = "record_product_data"
MAX_TOKENS = 8192
MAX_ATTEMPTS = 4
# Waits before attempts 2, 3, and 4.
BACKOFF_SECONDS = (0.5, 1.0, 2.0)


class ExtractionError(RuntimeError):
    """Raised when the model response is missing or does not match the schema.

    kind is "api" after a transient failure, "model" when the response
    has no tool call or does not match the schema, and "fatal" for other
    client errors that should stop the run.
    """

    def __init__(self, message: str, *, kind: str = "model") -> None:
        super().__init__(message)
        self.kind = kind
        self.latency_seconds: float | None = None
        self.usage: ExtractionUsage | None = None


class AnthropicClient:
    """Call Claude with one strict tool and validate the tool input."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.model = model
        self._api_key = api_key
        self._owns_http = http is None
        self._http = http or httpx.Client(timeout=120.0)
        self._sleep = sleep or time.sleep

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "AnthropicClient":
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
            "tools": [
                {
                    "name": TOOL_NAME,
                    "description": "Record extracted product fields from a supplier datasheet.",
                    "strict": True,
                    "input_schema": input_schema,
                }
            ],
            # Sonnet 5.5 returns HTTP 400 when tool_choice forces this tool.
            "tool_choice": {"type": "auto"},
            "output_config": {"effort": "low"},
            "messages": [
                {"role": "user", "content": build_prompt(schema, source_text, example)},
            ],
        }
        started = time.perf_counter()
        try:
            body = self._post(payload)
        except ExtractionError as exc:
            exc.latency_seconds = time.perf_counter() - started
            raise
        duration = time.perf_counter() - started
        usage = _optional_usage(body, self.model, duration)
        try:
            tool_input = _tool_input(body)
        except ExtractionError as exc:
            exc.latency_seconds = duration
            exc.usage = usage
            raise
        if usage is None:
            error = ExtractionError("Anthropic response did not include usage.")
            error.latency_seconds = duration
            raise error
        try:
            extraction = model_cls.model_validate(tool_input)
        except ValidationError as exc:
            error = ExtractionError(
                f"Anthropic tool call did not match the schema: {exc}",
                kind="model",
            )
            error.latency_seconds = duration
            error.usage = usage
            raise error from exc
        return ExtractionResult(extraction=extraction, usage=usage)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        last_error: ExtractionError | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._http.post(
                    API_URL,
                    headers={
                        "x-api-key": self._api_key,
                        "anthropic-version": API_VERSION,
                        "content-type": "application/json",
                    },
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                last_error = ExtractionError(
                    f"Anthropic request timed out: {exc}",
                    kind="api",
                )
                last_error.__cause__ = exc
            except httpx.TransportError as exc:
                last_error = ExtractionError(
                    f"Anthropic request failed: {exc}",
                    kind="api",
                )
                last_error.__cause__ = exc
            else:
                if response.status_code == 200:
                    return _json_body(response)
                detail = (
                    f"Anthropic request failed with status {response.status_code}: "
                    f"{_error_detail(response)}"
                )
                if _is_transient(response.status_code):
                    last_error = ExtractionError(detail, kind="api")
                else:
                    raise ExtractionError(detail, kind="fatal")
            if attempt == MAX_ATTEMPTS:
                assert last_error is not None
                raise last_error
            self._sleep(BACKOFF_SECONDS[attempt - 1])
        raise ExtractionError("Anthropic request failed.", kind="api")


def _is_transient(status: int) -> bool:
    return status == 429 or status == 529 or 500 <= status <= 599


def _json_body(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except json.JSONDecodeError as exc:
        raise ExtractionError("Anthropic response was not JSON.") from exc
    if not isinstance(body, dict):
        raise ExtractionError("Anthropic response was not an object.")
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
        raise ExtractionError("Anthropic response did not include usage.")
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        model = fallback_model
    return ExtractionUsage(
        model=model,
        input_tokens=_token_count(usage, "input_tokens"),
        output_tokens=_token_count(usage, "output_tokens"),
        duration_seconds=duration,
        thinking_tokens=_thinking_tokens(usage),
    )


def _thinking_tokens(usage: dict[str, Any]) -> int:
    details = usage.get("output_tokens_details")
    if details is None:
        return 0
    if not isinstance(details, dict) or "thinking_tokens" not in details:
        raise ExtractionError("Anthropic response did not include thinking_tokens.")
    return _token_count(details, "thinking_tokens")


def _token_count(usage: dict[str, Any], key: str) -> int:
    value = usage.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ExtractionError(f"Anthropic response did not include {key}.")
    return value


def _tool_input(payload: dict[str, Any]) -> dict[str, Any]:
    content = payload.get("content")
    if isinstance(content, list):
        for block in content:
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name") == TOOL_NAME
            ):
                tool_input = block.get("input")
                if isinstance(tool_input, dict):
                    return tool_input
                raise ExtractionError("Anthropic tool call input was not an object.")
    raise ExtractionError("Anthropic response did not call record_product_data.")


def _error_detail(response: httpx.Response) -> str:
    detail = response.text.strip().replace("\n", " ")
    if len(detail) > 500:
        return detail[:500] + "..."
    return detail
