"""Melious chat client. Mocked HTTP, plus one live smoke test."""

import json
import os
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx

from core.models import build_extraction_model
from core.schema import load_category_schema
from extraction.anthropic import ExtractionError
from extraction.openai_compat import DEFAULT_BASE_URL, OpenAICompatClient
from extraction.prompt import build_prompt

URL = f"{DEFAULT_BASE_URL}/chat/completions"
WIDGET_SCHEMA = """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    unit: g
    description: Weight
"""


def _widget(tmp_path: Path):
    path = tmp_path / "widget.yaml"
    path.write_text(WIDGET_SCHEMA, encoding="utf-8")
    schema = load_category_schema(path)
    return schema, build_extraction_model(schema)


def _record() -> dict:
    return {
        "weight_grams": {"value": 100, "evidence": "100 g", "confidence": "high"},
        "manufacturer": {"value": "Acme", "evidence": "Acme", "confidence": "high"},
        "model_name": {"value": None, "evidence": "", "confidence": "low"},
        "description": {"value": "A widget.", "evidence": "", "confidence": "low"},
    }


def _usage() -> dict:
    return {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "completion_tokens_details": {"reasoning_tokens": 40},
    }


def _ok(**overrides) -> httpx.Response:
    body = {
        "model": "gemma-4-31b",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "record_product_data",
                                "arguments": json.dumps(_record()),
                            },
                        }
                    ],
                },
            }
        ],
        "usage": _usage(),
        "billing_cost": {"energy": "2.62", "credits": "0.000262", "paid_with": "credits"},
    }
    body.update(overrides)
    return httpx.Response(200, json=body)


def _error(
    status: int,
    error_type: str,
    code: str,
    message: str = "no",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(
        status,
        headers=headers,
        json={"error": {"message": message, "type": error_type, "param": None, "code": code}},
    )


@respx.mock
def test_happy_path_sends_one_forced_tool_call(tmp_path: Path) -> None:
    route = respx.post(URL).mock(return_value=_ok())
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        result = client.extract(schema, "Weight: 100 g.", model)

    request = route.calls[0].request
    body = json.loads(request.content)
    assert request.headers["authorization"] == "Bearer test-key"
    assert body["model"] == "gemma-4-31b"
    assert body["max_tokens"] == 8192
    assert body["reasoning_effort"] == "low"
    assert body["parallel_tool_calls"] is False
    assert body["tool_choice"] == {
        "type": "function",
        "function": {"name": "record_product_data"},
    }
    assert body["tools"][0]["function"]["name"] == "record_product_data"
    assert "weight_grams" in body["tools"][0]["function"]["parameters"]["properties"]
    assert body["messages"] == [
        {"role": "user", "content": build_prompt(schema, "Weight: 100 g.", None)}
    ]
    assert "temperature" not in body
    assert result.extraction.weight_grams.value == 100
    assert result.usage.model == "gemma-4-31b"
    assert result.usage.input_tokens == 1000
    assert result.usage.output_tokens == 100
    assert result.usage.thinking_tokens == 40
    assert result.usage.billed_eur == Decimal("0.000262")


@respx.mock
def test_object_arguments_are_accepted(tmp_path: Path) -> None:
    payload = _ok().json()
    payload["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = _record()
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        result = client.extract(schema, "Weight: 100 g.", model)

    assert result.extraction.manufacturer.value == "Acme"


@respx.mock
def test_missing_billing_cost_leaves_billed_eur_empty(tmp_path: Path) -> None:
    payload = _ok().json()
    del payload["billing_cost"]
    respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        result = client.extract(schema, "Weight: 100 g.", model)

    assert result.usage.billed_eur is None


@respx.mock
def test_missing_tool_call_is_a_model_error_without_retry(tmp_path: Path) -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "no"}}],
                "usage": _usage(),
                "billing_cost": {"credits": "0.000001"},
            },
        )
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "model"
    assert caught.value.usage is not None
    assert caught.value.usage.input_tokens == 1000
    assert route.call_count == 1


@respx.mock
def test_invalid_json_arguments_are_a_model_error(tmp_path: Path) -> None:
    payload = _ok().json()
    payload["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{"
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "model"
    assert "JSON" in str(caught.value)
    assert caught.value.usage is not None
    assert route.call_count == 1


@respx.mock
def test_finish_reason_length_is_a_model_error(tmp_path: Path) -> None:
    payload = _ok().json()
    payload["choices"][0]["finish_reason"] = "length"
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=payload))
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "model"
    assert "length" in str(caught.value)
    assert caught.value.usage is not None
    assert caught.value.usage.thinking_tokens == 40
    assert route.call_count == 1


@respx.mock
def test_billing_refusal_is_quota_and_is_not_retried(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        return_value=_error(429, "billing_error", "billing_insufficient_balance")
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "quota"
    assert route.call_count == 1
    assert slept == []


@respx.mock
def test_insufficient_quota_is_quota(tmp_path: Path) -> None:
    route = respx.post(URL).mock(return_value=_error(429, "billing_error", "insufficient_quota"))
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "quota"
    assert route.call_count == 1


@respx.mock
def test_rate_limit_honors_retry_after(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        side_effect=[
            _error(429, "rate_limit_exceeded", "rate_limit_exceeded", headers={"Retry-After": "0.25"}),
            _ok(),
        ]
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        client.extract(schema, "Weight: 100 g.", model)

    assert route.call_count == 2
    assert slept == [0.25]


@respx.mock
def test_flat_rate_limit_is_retried(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        side_effect=[
            httpx.Response(
                429,
                headers={"Retry-After": "1.5"},
                json={"code": "RATE_LIMIT_EXCEEDED", "message": "Too many requests."},
            ),
            _ok(),
        ]
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        client.extract(schema, "Weight: 100 g.", model)

    assert route.call_count == 2
    assert slept == [1.5]


@respx.mock
def test_retry_after_of_sixty_seconds_is_slept(tmp_path: Path) -> None:
    slept: list[float] = []
    respx.post(URL).mock(
        side_effect=[
            _error(429, "rate_limit_exceeded", "rate_limit_exceeded", headers={"Retry-After": "60"}),
            _ok(),
        ]
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        client.extract(schema, "Weight: 100 g.", model)

    assert slept == [60.0]


@respx.mock
def test_retry_after_above_sixty_seconds_is_not_slept(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        return_value=_error(
            429,
            "rate_limit_exceeded",
            "rate_limit_exceeded",
            headers={"Retry-After": "61"},
        )
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "api"
    assert route.call_count == 1
    assert slept == []


@respx.mock
def test_service_unavailable_is_retried_then_api(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        side_effect=[_error(503, "server_error", "provider_error") for _ in range(4)]
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "api"
    assert route.call_count == 4
    assert slept == [0.5, 1.0, 2.0]


@respx.mock
def test_internal_error_is_retried_once(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        side_effect=[_error(500, "server_error", "system_internal_error") for _ in range(2)]
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "api"
    assert route.call_count == 2
    assert slept == [0.5]


@respx.mock
def test_hold_creation_failure_is_retried_once(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(URL).mock(
        side_effect=[
            _error(429, "billing_error", "billing_hold_creation_failed"),
            _ok(),
        ]
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=slept.append) as client:
        client.extract(schema, "Weight: 100 g.", model)

    assert route.call_count == 2
    assert slept == [0.5]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
@respx.mock
def test_client_errors_are_fatal(tmp_path: Path, status: int) -> None:
    route = respx.post(URL).mock(
        return_value=_error(status, "invalid_request_error", "invalid_request_error", "bad request")
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "fatal"
    assert route.call_count == 1


@respx.mock
def test_context_length_code_is_a_model_error(tmp_path: Path) -> None:
    route = respx.post(URL).mock(
        return_value=_error(
            400,
            "invalid_request_error",
            "context_length_exceeded",
            "Input exceeds the model's context window.",
        )
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "model"
    assert "context" in str(caught.value)
    assert route.call_count == 1


@respx.mock
def test_context_message_without_the_code_is_a_model_error(tmp_path: Path) -> None:
    route = respx.post(URL).mock(
        return_value=_error(
            400,
            "invalid_request_error",
            "invalid_request_error",
            "The prompt context is too long.",
        )
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "model"
    assert route.call_count == 1


@respx.mock
def test_context_wording_on_401_stays_fatal(tmp_path: Path) -> None:
    route = respx.post(URL).mock(
        return_value=_error(401, "authentication_error", "invalid_api_key", "context window")
    )
    schema, model = _widget(tmp_path)

    with OpenAICompatClient("test-key", model="gemma-4-31b", sleep=lambda _s: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "fatal"
    assert route.call_count == 1


@pytest.mark.live
def test_live_smoke_extracts_inline_datasheet(tmp_path: Path) -> None:
    api_key = os.environ.get("MELIOUS_API_KEY", "").strip()
    if not api_key:
        pytest.skip("MELIOUS_API_KEY is not set")
    base_url = os.environ.get("MELIOUS_BASE_URL", "").strip() or DEFAULT_BASE_URL
    schema, model = _widget(tmp_path)
    source = "Manufacturer: Acme. Model: W1. Weight: 100 g."

    with OpenAICompatClient(api_key, model="gemma-4-31b", base_url=base_url) as client:
        result = client.extract(schema, source, model)

    assert result.extraction.manufacturer.value == "Acme"
    assert result.extraction.weight_grams.value == 100
    assert result.usage.input_tokens > 0
    assert result.usage.output_tokens > 0
