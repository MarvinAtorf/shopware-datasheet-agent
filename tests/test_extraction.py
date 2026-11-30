"""Tests for dynamic models, prompts, PDF text, and mocked extraction."""

import json
import os
from pathlib import Path

import httpx
import pytest
import respx
from pydantic import ValidationError

from core.models import build_extraction_model
from core.schema import load_category_schema
from extraction.anthropic import API_URL, DEFAULT_MODEL, AnthropicClient, ExtractionError
from extraction.pipeline import extract_datasheet
from extraction.prompt import build_prompt
from extraction.tool_schema import tool_input_schema
from ingest.pdf import IngestError, extract_text

WIDGET_SCHEMA = """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    unit: g
    description: Weight
"""


def _write_schema(path: Path) -> Path:
    path.write_text(WIDGET_SCHEMA, encoding="utf-8")
    return path


def _record() -> dict:
    return {
        "weight_grams": {
            "value": 100,
            "evidence": "Weight: 100 g",
            "confidence": "high",
        },
        "manufacturer": {
            "value": "Acme",
            "evidence": "Manufacturer: Acme",
            "confidence": "high",
        },
        "model_name": {"value": None, "evidence": "", "confidence": "low"},
        "description": {
            "value": "A compact widget for testing.",
            "evidence": "",
            "confidence": "medium",
        },
    }


def _minimal_pdf(text: str) -> bytes:
    """Build a one-page PDF whose only text is a single Helvetica string."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 18 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    chunks = [b"%PDF-1.4\n"]
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(sum(len(chunk) for chunk in chunks))
        chunks.append(f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_at = sum(len(chunk) for chunk in chunks)
    xref = [f"xref\n0 {len(objects) + 1}\n".encode("ascii"), b"0000000000 65535 f \n"]
    xref.extend(f"{offset:010d} 00000 n \n".encode("ascii") for offset in offsets[1:])
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode("ascii")
    return b"".join(chunks + xref + [trailer])


def _assert_objects_closed(node: object) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
        for value in node.values():
            _assert_objects_closed(value)
    elif isinstance(node, list):
        for item in node:
            _assert_objects_closed(item)


def test_dynamic_model_accepts_null_and_rejects_bad_confidence(tmp_path: Path) -> None:
    schema = load_category_schema(_write_schema(tmp_path / "widget.yaml"))
    model = build_extraction_model(schema)
    payload = _record()
    payload["weight_grams"]["value"] = None

    parsed = model.model_validate(payload)

    assert parsed.weight_grams.value is None
    assert parsed.manufacturer.value == "Acme"
    payload["weight_grams"]["confidence"] = "certain"
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_float_and_bool_fields_round_trip_through_the_model(tmp_path: Path) -> None:
    path = tmp_path / "gauge.yaml"
    path.write_text(
        """
category: gauge
label: Gauge
fields:
  - name: length_mm
    type: float
    unit: mm
    description: Length
  - name: ready
    type: bool
    description: Ready
""",
        encoding="utf-8",
    )
    schema = load_category_schema(path)
    tool_schema = tool_input_schema(schema)
    length_value = tool_schema["properties"]["length_mm"]["properties"]["value"]
    ready_value = tool_schema["properties"]["ready"]["properties"]["value"]

    assert length_value["type"] == ["number", "null"]
    assert ready_value["type"] == ["boolean", "null"]

    parsed = build_extraction_model(schema).model_validate(
        {
            "length_mm": {"value": 12.5, "evidence": "12.5 mm", "confidence": "high"},
            "ready": {"value": True, "evidence": "ready", "confidence": "medium"},
            "manufacturer": {"value": None, "evidence": "", "confidence": "low"},
            "model_name": {"value": None, "evidence": "", "confidence": "low"},
            "description": {"value": "A small gauge.", "evidence": "", "confidence": "low"},
        }
    )

    assert parsed.length_mm.value == 12.5
    assert parsed.ready.value is True


def test_prompt_uses_the_loaded_schema_only(tmp_path: Path) -> None:
    schema = load_category_schema(_write_schema(tmp_path / "widget.yaml"))
    prompt = build_prompt(schema, "Manufacturer: Acme. Weight: 100 g.")

    assert "weight_grams" in prompt
    assert "Unit: g." in prompt
    assert "Never guess" in prompt
    assert "2-3 sentences" in prompt
    assert "Manufacturer: Acme. Weight: 100 g." in prompt
    assert "power_watts" not in prompt
    assert "has_grinder" not in prompt


def test_tool_schema_is_closed_and_category_agnostic(tmp_path: Path) -> None:
    schema = load_category_schema(_write_schema(tmp_path / "widget.yaml"))
    tool_schema = tool_input_schema(schema)
    encoded = json.dumps(tool_schema)

    assert set(tool_schema["properties"]) == {
        "weight_grams",
        "manufacturer",
        "model_name",
        "description",
    }
    assert tool_schema["required"] == list(tool_schema["properties"])
    value = tool_schema["properties"]["weight_grams"]["properties"]["value"]
    assert value["type"] == ["integer", "null"]
    assert "$ref" not in encoded
    assert "anyOf" not in encoded
    assert "power_watts" not in encoded
    _assert_objects_closed(tool_schema)


def test_pdf_text_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "datasheet.pdf"
    path.write_bytes(_minimal_pdf("Manufacturer: Acme. Weight: 100 g."))

    assert extract_text(path) == "Manufacturer: Acme. Weight: 100 g."


def test_unreadable_pdf_raises(tmp_path: Path) -> None:
    path = tmp_path / "notes.pdf"
    path.write_bytes(b"not a pdf")

    with pytest.raises(IngestError, match="Cannot read PDF"):
        extract_text(path)


@respx.mock
def test_end_to_end_with_mocked_llm(tmp_path: Path) -> None:
    pdf_path = tmp_path / "datasheet.pdf"
    pdf_path.write_bytes(_minimal_pdf("Manufacturer: Acme. Weight: 100 g."))
    schema_path = _write_schema(tmp_path / "widget.yaml")
    route = respx.post(API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "model": DEFAULT_MODEL,
                "usage": {"input_tokens": 120, "output_tokens": 40},
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_test",
                        "name": "record_product_data",
                        "input": _record(),
                    }
                ],
            },
        )
    )

    with AnthropicClient("test-key") as client:
        result = extract_datasheet(pdf_path, schema_path, client)

    request = route.calls[0].request
    body = json.loads(request.content)
    assert request.headers["x-api-key"] == "test-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert body["model"] == DEFAULT_MODEL
    assert body["tool_choice"] == {"type": "auto"}
    assert body["output_config"] == {"effort": "low"}
    assert "temperature" not in body
    assert "thinking" not in body
    assert body["tools"][0]["strict"] is True
    assert body["tools"][0]["name"] == "record_product_data"
    assert "weight_grams" in body["tools"][0]["input_schema"]["properties"]
    assert "power_watts" not in json.dumps(body)
    assert "Manufacturer: Acme. Weight: 100 g." in body["messages"][0]["content"]
    assert result.extraction.weight_grams.value == 100
    assert result.extraction.manufacturer.value == "Acme"
    assert result.extraction.model_name.value is None
    assert result.usage.model == DEFAULT_MODEL
    assert result.usage.input_tokens == 120
    assert result.usage.output_tokens == 40
    assert result.usage.duration_seconds >= 0


@respx.mock
def test_missing_tool_call_raises(tmp_path: Path) -> None:
    pdf_path = tmp_path / "datasheet.pdf"
    pdf_path.write_bytes(_minimal_pdf("Manufacturer: Acme. Weight: 100 g."))
    schema_path = _write_schema(tmp_path / "widget.yaml")
    respx.post(API_URL).mock(
        return_value=httpx.Response(
            200,
            json={"content": [{"type": "text", "text": "I could not extract that."}]},
        )
    )

    with AnthropicClient("test-key") as client:
        with pytest.raises(ExtractionError, match="record_product_data"):
            extract_datasheet(pdf_path, schema_path, client)


@respx.mock
def test_missing_usage_raises(tmp_path: Path) -> None:
    schema = load_category_schema(_write_schema(tmp_path / "widget.yaml"))
    model = build_extraction_model(schema)
    respx.post(API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "tool_use",
                        "name": "record_product_data",
                        "input": _record(),
                    }
                ]
            },
        )
    )

    with AnthropicClient("test-key") as client:
        with pytest.raises(ExtractionError, match="usage"):
            client.extract(schema, "Manufacturer: Acme.", model)


@pytest.mark.live
def test_live_smoke_extracts_inline_datasheet(tmp_path: Path) -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        pytest.skip("ANTHROPIC_API_KEY is not set")
    schema = load_category_schema(_write_schema(tmp_path / "widget.yaml"))
    model = build_extraction_model(schema)
    source = "Manufacturer: Acme. Model: W1. Weight: 100 g."

    with AnthropicClient(api_key) as client:
        result = client.extract(schema, source, model)

    assert result.extraction.manufacturer.value == "Acme"
    assert result.extraction.weight_grams.value == 100
    assert result.usage.input_tokens > 0
    assert result.usage.output_tokens > 0
