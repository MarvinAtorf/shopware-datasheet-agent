"""Review UI tests with a fake LLM and a mocked Shopware Admin API."""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from extraction.result import ExtractionResult, ExtractionUsage
from review.app import create_app, create_app_from_env
from shopware.client import ShopwareClient
from shopware.mapping import build_custom_field_set, load_category_schema

BASE = "http://shopware.test"
ROOT = Path(__file__).resolve().parents[1]
PDF_TEXT = "Weight: 100 g. Length: 12.5 mm. Ready: no. Manufacturer: Acme. weight unknown."
WIDGET_SCHEMA = """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    unit: g
    description: Weight
  - name: length_mm
    type: float
    unit: mm
    description: Length
  - name: ready
    type: bool
    description: Ready
"""
USAGE = ExtractionUsage(
    model="claude-test",
    input_tokens=120,
    output_tokens=40,
    duration_seconds=1.25,
)


class FakeLLM:
    """Stand-in for the Anthropic client. assess_fields still runs for real."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def extract(self, schema: dict, source_text: str, model_cls: type) -> ExtractionResult:
        self.calls += 1
        return ExtractionResult(
            extraction=model_cls.model_validate(self.payload),
            usage=USAGE,
        )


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


def _field(name: str, value: object, evidence: str, confidence: str = "high") -> dict:
    return {"value": value, "evidence": evidence, "confidence": confidence}


def _payload(**overrides: dict) -> dict:
    payload = {
        "weight_grams": _field("weight_grams", 100, "Weight: 100 g"),
        "length_mm": _field("length_mm", 12.5, "Length: 12.5 mm"),
        "ready": _field("ready", False, "Ready: no"),
        "manufacturer": _field("manufacturer", "Acme", "Manufacturer: Acme"),
        "model_name": _field("model_name", None, "", "low"),
        "description": _field("description", "A small widget.", "", "medium"),
    }
    payload.update(overrides)
    return payload


def _product() -> dict:
    return {
        "id": "p1",
        "productNumber": "SW10001",
        "name": "Demo press",
        "description": "Old description",
        "customFields": {
            "custom_widget_weight_grams": 50,
            "custom_widget_length_mm": 9.0,
            "custom_widget_ready": True,
            "custom_widget_manufacturer": "Old",
        },
    }


def _stored_custom_fields(schema_dir: Path) -> list[dict]:
    schema = load_category_schema(schema_dir / "widget.yaml")
    field_set = build_custom_field_set(schema)
    return [
        {
            "id": f"cf-{index}",
            "name": field["name"],
            "type": field["type"],
            "config": field["config"],
        }
        for index, field in enumerate(field_set["customFields"], start=1)
    ]


@contextmanager
def _world(
    tmp_path: Path,
    payload: dict | None = None,
    *,
    patch_responses: list[httpx.Response] | None = None,
    field_set_exists: bool = False,
    product: dict | None = None,
    mismatch_name: str | None = None,
) -> Iterator[tuple[TestClient, FastAPI, respx.MockRouter, respx.Route, respx.Route]]:
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    (schema_dir / "widget.yaml").write_text(WIDGET_SCHEMA, encoding="utf-8")
    upload_dir = tmp_path / "uploads"
    db_path = tmp_path / "review.sqlite"
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{BASE}/api/oauth/token").mock(
            return_value=httpx.Response(200, json={"access_token": "tok"})
        )
        router.post(f"{BASE}/api/search/product").mock(
            return_value=httpx.Response(200, json={"data": [product or _product()]})
        )
        router.post(f"{BASE}/api/search/custom-field-set").mock(
            return_value=httpx.Response(
                200,
                json={"data": [{"id": "set-1"}] if field_set_exists else []},
            )
        )
        stored_fields = _stored_custom_fields(schema_dir)
        if mismatch_name is not None:
            stored_fields = [
                {**field, "type": "text"} if field["name"] == mismatch_name else field
                for field in stored_fields
            ]
        router.post(f"{BASE}/api/search/custom-field").mock(
            return_value=httpx.Response(200, json={"data": stored_fields})
        )
        create_route = router.post(f"{BASE}/api/custom-field-set").mock(
            return_value=httpx.Response(204)
        )
        patch_route = router.patch(f"{BASE}/api/product/p1").mock(
            side_effect=patch_responses or [httpx.Response(204)]
        )
        with ShopwareClient(BASE, "id", "secret") as shopware:
            app = create_app(
                shopware=shopware,
                llm=FakeLLM(payload or _payload()),
                db_path=db_path,
                upload_dir=upload_dir,
                schema_dir=schema_dir,
            )
            with TestClient(app) as client:
                yield client, app, router, create_route, patch_route


def _writes(router: respx.MockRouter) -> list[tuple[str, str]]:
    writes = []
    for call in router.calls:
        path = call.request.url.path
        if call.request.method == "PATCH" or path == "/api/custom-field-set":
            writes.append((call.request.method, path))
    return writes


def _start_run(client: TestClient, text: str = PDF_TEXT) -> tuple[int, httpx.Response]:
    response = client.post(
        "/runs",
        data={"product_id": "p1", "category": "widget"},
        files={"datasheet": ("sheet.pdf", _minimal_pdf(text), "application/pdf")},
    )
    assert response.status_code == 200, response.text
    match = re.search(r'data-run-id="(\d+)"', response.text)
    assert match is not None, response.text
    return int(match.group(1)), response


def _row(html: str, name: str) -> str:
    match = re.search(rf'<tr id="field-{name}"[\s\S]*?</tr>', html)
    assert match is not None, name
    return match.group(0)


def _decision(app, run_id: int, field_name: str) -> sqlite3.Row:
    connection = sqlite3.connect(app.state.db_path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT * FROM field_decisions
            WHERE run_id = ? AND field_name = ?
            """,
            (run_id, field_name),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None
    return row


def _run_row(app, run_id: int) -> sqlite3.Row:
    connection = sqlite3.connect(app.state.db_path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    finally:
        connection.close()
    assert row is not None
    return row


def test_runtime_directories_are_gitignored() -> None:
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "uploads/" in text
    assert "data/" in text


def test_create_app_from_env_names_missing_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ANTHROPIC_API_KEY",
        "SHOPWARE_URL",
        "SHOPWARE_ACCESS_KEY_ID",
        "SHOPWARE_SECRET_ACCESS_KEY",
        "APP_NAME",
        "APP_SECRET",
        "APP_URL_INTERNAL",
        "APP_URL_PUBLIC",
    ):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("SHOPWARE_DEMO_PRODUCT_NUMBER", "SWDEMO")

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY") as caught:
        create_app_from_env()

    message = str(caught.value)
    assert "SHOPWARE_ACCESS_KEY_ID" in message
    assert "APP_SECRET" in message
    assert "APP_URL_PUBLIC" in message
    assert "SHOPWARE_DEMO_PRODUCT_NUMBER" not in message


def _set_required_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in (
        ("ANTHROPIC_API_KEY", "test-key"),
        ("SHOPWARE_URL", "http://shopware.test"),
        ("SHOPWARE_ACCESS_KEY_ID", "id"),
        ("SHOPWARE_SECRET_ACCESS_KEY", "secret"),
        ("APP_NAME", "DatasheetAgent"),
        ("APP_SECRET", "ab" * 32),
        ("APP_URL_INTERNAL", "http://app:8000"),
        ("APP_URL_PUBLIC", "http://localhost:8000"),
    ):
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize(
    ("configured", "expected"),
    [("", "claude-haiku-5-5"), ("claude-sonnet-5-5", "claude-sonnet-5-5")],
)
def test_create_app_from_env_picks_the_extraction_model(
    monkeypatch: pytest.MonkeyPatch, configured: str, expected: str
) -> None:
    import review.app as review_app

    _set_required_env(monkeypatch)
    monkeypatch.setenv("EXTRACTION_MODEL", configured)
    captured: dict[str, object] = {}
    monkeypatch.setattr(review_app, "create_app", lambda **kwargs: captured.update(kwargs))

    create_app_from_env()

    assert captured["llm"].model == expected


def test_start_page_lists_categories_and_loads_vendored_htmx(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, _app, _router, _create_route, _patch_route):
        page = client.get("/")
        script = client.get("/static/htmx.min.js")

    assert page.status_code == 200
    assert "Widget" in page.text
    assert 'value="widget"' in page.text
    assert "/static/htmx.min.js" in page.text
    assert "Extracting fields" in page.text
    assert 'hx-indicator="#extracting"' in page.text
    assert script.status_code == 200
    assert "2.0.11" in script.text


def test_start_page_serves_inter_and_shopware_tokens(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, _app, _router, _create_route, _patch_route):
        page = client.get("/")
        regular = client.get("/static/fonts/inter-latin-400.woff2")
        semibold = client.get("/static/fonts/inter-latin-600.woff2")

    assert page.status_code == 200
    assert "var(--color-interaction-primary-default)" in page.text
    assert "/static/fonts/inter-latin-400.woff2" in page.text
    assert regular.status_code == 200
    assert regular.content[:4] == b"wOF2"
    assert semibold.status_code == 200
    assert semibold.content[:4] == b"wOF2"


def test_product_search_queries_number_or_name(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, _app, router, _create_route, _patch_route):
        blank = client.get("/products")
        assert "Enter a product number or name." in blank.text
        assert not any(call.request.url.path == "/api/search/product" for call in router.calls)

        found = client.get("/products", params={"q": "press"})

        search_calls = [
            call for call in router.calls if call.request.url.path == "/api/search/product"
        ]
        body = json.loads(search_calls[-1].request.content)
        assert found.status_code == 200
        assert "SW10001" in found.text
        assert "Demo press" in found.text
        assert body["filter"] == [
            {
                "type": "multi",
                "operator": "or",
                "queries": [
                    {"type": "contains", "field": "productNumber", "value": "press"},
                    {"type": "contains", "field": "name", "value": "press"},
                ],
            }
        ]
        assert _writes(router) == []


def test_missing_product_name_is_blank(tmp_path: Path) -> None:
    product = _product()
    product["name"] = None
    with _world(tmp_path, product=product) as (client, _app, _router, _create_route, _patch_route):
        found = client.get("/products", params={"q": "SW10001"})

    assert found.status_code == 200
    assert "SW10001" in found.text
    assert "None" not in found.text


def test_review_page_shows_usage_units_and_logs_the_run(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, app, _router, _create_route, _patch_route):
        run_id, page = _start_run(client)

    assert "Model claude-test." in page.text
    assert "Input tokens 120." in page.text
    assert "Output tokens 40." in page.text
    assert "Duration 1.25 s." in page.text
    weight = _row(page.text, "weight_grams")
    length = _row(page.text, "length_mm")
    description = _row(page.text, "description")
    assert 'class="unit">g<' in weight
    assert "Weight: 100 g" in weight
    assert "status-supported" in weight
    assert ">50<" in weight or "50 " in weight
    assert 'class="unit">mm<' in length
    assert 'class="unit"' not in description
    assert "Old description" in description
    assert "generated" in description
    assert '<textarea name="value" rows="3"' in description
    assert "A small widget." in description
    manufacturer = _row(page.text, "manufacturer")
    assert "<textarea" not in manufacturer
    assert '<input name="value"' in manufacturer
    primary = page.text.split("Primary actions", 1)[1].split("Review table", 1)[0]
    assert "/accept" not in primary
    assert 'tr[data-decision="accept"] form[action*="/accept"] button' in page.text
    row = _run_row(app, run_id)
    assert row["product_id"] == "p1"
    assert row["product_number"] == "SW10001"
    assert row["category"] == "widget"
    assert row["model"] == "claude-test"
    assert row["input_tokens"] == 120
    assert row["output_tokens"] == 40
    assert row["duration_seconds"] == 1.25
    assert row["created_at"].endswith("Z")
    pdf_path = Path(row["pdf_path"])
    assert pdf_path.is_file()
    assert pdf_path.parent == app.state.upload_dir
    stored = _decision(app, run_id, "weight_grams")
    assert stored["status"] == "supported"
    assert json.loads(stored["proposed_value"]) == 100
    assert stored["decision"] is None
    assert _decision(app, run_id, "model_name")["status"] == "missing"
    assert _decision(app, run_id, "description")["status"] == "generated"


def test_review_header_and_rounding_badge(tmp_path: Path) -> None:
    payload = _payload(weight_grams=_field("weight_grams", 10, "10,4 g"))
    with _world(tmp_path, payload=payload) as (client, _app, _router, _create_route, _patch_route):
        _run_id, page = _start_run(client, "Weight: 10,4 g")

    header = re.search(r"<thead>[\s\S]*?</thead>", page.text)
    assert header is not None
    for name in (
        "Field",
        "Proposed",
        "Current Shopware",
        "Evidence",
        "Status",
        "Decision",
        "Review",
        "Edit",
    ):
        assert f"<th>{name}</th>" in header.group(0)
    assert "Rounding" not in header.group(0)
    cells = re.findall(r"<td[\s\S]*?</td>", _row(page.text, "weight_grams"))
    assert "status-supported" in cells[4]
    assert "rounded" in cells[4]
    assert "rounded" not in cells[5]


def test_accept_reject_and_edit(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        accepted = client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        assert accepted.status_code == 200
        assert 'data-decision="accept"' in accepted.text
        assert 'aria-pressed="true">Accept<' in accepted.text
        assert _decision(app, run_id, "weight_grams")["decision"] == "accept"
        assert json.loads(_decision(app, run_id, "weight_grams")["final_value"]) == 100

        rejected = client.post(f"/runs/{run_id}/fields/weight_grams/reject")
        assert rejected.status_code == 200
        assert 'data-decision="reject"' in rejected.text
        assert 'aria-pressed="true">Reject<' in rejected.text
        assert _decision(app, run_id, "weight_grams")["decision"] == "reject"
        assert _decision(app, run_id, "weight_grams")["final_value"] is None

        edited = client.post(
            f"/runs/{run_id}/fields/weight_grams/edit",
            data={"value": "80"},
        )
        assert edited.status_code == 200
        assert 'data-decision="edit"' in edited.text
        assert 'aria-label="Save edit for weight_grams" aria-pressed="true">Save<' in edited.text
        assert json.loads(_decision(app, run_id, "weight_grams")["final_value"]) == 80


def test_long_description_previews_and_approve_keeps_the_full_text(tmp_path: Path) -> None:
    long = (
        "A compact fully automatic coffee machine with a ceramic grinder "
        "and a milk system."
    )
    assert len(long) > 60
    payload = _payload(description=_field("description", long, "", "medium"))
    with _world(tmp_path, payload=payload) as (
        client,
        app,
        _router,
        _create_route,
        patch_route,
    ):
        run_id, page = _start_run(client)
        description = _row(page.text, "description")
        weight = _row(page.text, "weight_grams")

        assert "<details" in description
        assert f"{long[:60]}…" in description
        assert long in description
        assert "<textarea" in description
        assert "<details" not in weight

        client.post(f"/runs/{run_id}/fields/description/accept")
        approved = client.post(f"/runs/{run_id}/approve")

    assert approved.status_code == 200
    assert json.loads(patch_route.calls.last.request.content)["description"] == long


def test_float_edit_accepts_comma_and_point(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        comma = client.post(
            f"/runs/{run_id}/fields/length_mm/edit",
            data={"value": "1,5"},
        )
        assert comma.status_code == 200, comma.text
        assert 'data-decision="edit"' in comma.text
        assert 'value="1.5"' in comma.text
        assert 'class="unit">mm<' in comma.text
        assert json.loads(_decision(app, run_id, "length_mm")["final_value"]) == 1.5

        point = client.post(
            f"/runs/{run_id}/fields/length_mm/edit",
            data={"value": "1.5"},
        )
        assert point.status_code == 200, point.text
        assert json.loads(_decision(app, run_id, "length_mm")["final_value"]) == 1.5

        thousands = client.post(
            f"/runs/{run_id}/fields/length_mm/edit",
            data={"value": "1.500"},
        )
        assert thousands.status_code == 422
        assert "Enter a number." in thousands.text
        assert 'value="1.500"' in thousands.text
        assert json.loads(_decision(app, run_id, "length_mm")["final_value"]) == 1.5

        comma_thousands = client.post(
            f"/runs/{run_id}/fields/length_mm/edit",
            data={"value": "1,500"},
        )
        assert comma_thousands.status_code == 422
        assert json.loads(_decision(app, run_id, "length_mm")["final_value"]) == 1.5


def test_invalid_edit_returns_error(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        integer = client.post(
            f"/runs/{run_id}/fields/weight_grams/edit",
            data={"value": "abc"},
        )
        decimal = client.post(
            f"/runs/{run_id}/fields/weight_grams/edit",
            data={"value": "1,5"},
        )
        boolean = client.post(
            f"/runs/{run_id}/fields/ready/edit",
            data={"value": "yes"},
        )

    assert integer.status_code == 422
    assert "Enter an integer." in integer.text
    assert "Internal Server Error" not in integer.text
    assert decimal.status_code == 422
    assert "Enter an integer." in decimal.text
    assert boolean.status_code == 422
    assert "Enter true or false." in boolean.text
    assert _decision(app, run_id, "weight_grams")["decision"] is None
    assert _decision(app, run_id, "ready")["decision"] is None


def test_unsupported_accept_requires_edit(tmp_path: Path) -> None:
    payload = _payload(
        weight_grams=_field("weight_grams", 100, "not in the sheet", "low"),
    )
    with _world(tmp_path, payload) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        assert _decision(app, run_id, "weight_grams")["status"] == "unsupported"
        refused = client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        assert refused.status_code == 422
        assert "Edit it before accepting." in refused.text
        assert _decision(app, run_id, "weight_grams")["decision"] is None

        edited = client.post(
            f"/runs/{run_id}/fields/weight_grams/edit",
            data={"value": "80"},
        )
        assert edited.status_code == 200
        assert _decision(app, run_id, "weight_grams")["decision"] == "edit"
        assert json.loads(_decision(app, run_id, "weight_grams")["final_value"]) == 80


def test_inconsistent_accept_requires_edit(tmp_path: Path) -> None:
    payload = _payload(weight_grams=_field("weight_grams", 999, "Weight: 100 g"))
    with _world(tmp_path, payload) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        assert _decision(app, run_id, "weight_grams")["status"] == "inconsistent"
        refused = client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        assert refused.status_code == 422
        assert "inconsistent" in refused.text
        assert _decision(app, run_id, "weight_grams")["decision"] is None


def test_missing_cannot_be_accepted(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        refused = client.post(f"/runs/{run_id}/fields/model_name/accept")
        edited = client.post(
            f"/runs/{run_id}/fields/model_name/edit",
            data={"value": "EP2230"},
        )

    assert refused.status_code == 422
    assert "Enter a value instead of accepting it." in refused.text
    assert edited.status_code == 200
    assert json.loads(_decision(app, run_id, "model_name")["final_value"]) == "EP2230"


def test_unverified_can_be_accepted(tmp_path: Path) -> None:
    payload = _payload(weight_grams=_field("weight_grams", 5, "weight unknown", "low"))
    with _world(tmp_path, payload) as (client, app, _router, _create_route, _patch_route):
        run_id, _page = _start_run(client)
        assert _decision(app, run_id, "weight_grams")["status"] == "unverified"
        accepted = client.post(f"/runs/{run_id}/fields/weight_grams/accept")

    assert accepted.status_code == 200
    assert _decision(app, run_id, "weight_grams")["decision"] == "accept"
    assert json.loads(_decision(app, run_id, "weight_grams")["final_value"]) == 5


def test_nothing_is_written_before_approve(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, _app, router, create_route, patch_route):
        client.get("/products", params={"q": "SW10001"})
        run_id, _page = _start_run(client)
        client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        client.post(f"/runs/{run_id}/fields/manufacturer/reject")
        client.post(f"/runs/{run_id}/fields/length_mm/edit", data={"value": "1,5"})

        assert _writes(router) == []
        assert not create_route.called
        assert not patch_route.called


def test_approve_writes_only_accepted_fields(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, _app, _router, create_route, patch_route):
        run_id, _page = _start_run(client)
        client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        client.post(f"/runs/{run_id}/fields/length_mm/edit", data={"value": "1,5"})
        client.post(f"/runs/{run_id}/fields/ready/accept")
        client.post(f"/runs/{run_id}/fields/manufacturer/reject")
        assert not create_route.called
        assert not patch_route.called

        approved = client.post(f"/runs/{run_id}/approve")

    assert approved.status_code == 200
    assert "Approved" in approved.text
    assert "Shopware status: 204" in approved.text
    assert "weight_grams: 100" in approved.text
    assert "length_mm: 1.5" in approved.text
    assert "ready: false" in approved.text
    assert "manufacturer" not in approved.text
    assert "description" not in approved.text
    assert "Custom field set: created" in approved.text
    assert json.loads(patch_route.calls.last.request.content) == {
        "customFields": {
            "custom_widget_weight_grams": 100,
            "custom_widget_length_mm": 1.5,
            "custom_widget_ready": False,
        }
    }
    created = json.loads(create_route.calls.last.request.content)
    assert created["name"] == "custom_widget"
    assert create_route.call_count == 1
    assert patch_route.call_count == 1


def test_description_is_written_only_when_accepted(tmp_path: Path) -> None:
    with _world(tmp_path) as (client, _app, router, create_route, patch_route):
        run_id, _page = _start_run(client)
        client.post(f"/runs/{run_id}/fields/description/accept")
        approved = client.post(f"/runs/{run_id}/approve")

    assert approved.status_code == 200
    assert "description: A small widget." in approved.text
    assert "Custom field set: not needed" in approved.text
    assert json.loads(patch_route.calls.last.request.content) == {
        "description": "A small widget."
    }
    assert not create_route.called
    assert not any(call.request.url.path == "/api/search/custom-field-set" for call in router.calls)


def test_second_approve_does_not_patch(tmp_path: Path) -> None:
    responses = [httpx.Response(204), httpx.Response(500, text="should-not-be-sent")]
    with _world(tmp_path, patch_responses=responses) as (
        client,
        app,
        _router,
        create_route,
        patch_route,
    ):
        run_id, _page = _start_run(client)
        client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        first = client.post(f"/runs/{run_id}/approve")
        assert first.status_code == 200
        assert "Approved" in first.text
        assert patch_route.call_count == 1
        assert create_route.call_count == 1

        second = client.post(f"/runs/{run_id}/approve")
        locked = client.post(
            f"/runs/{run_id}/fields/weight_grams/edit",
            data={"value": "1"},
        )

    assert locked.status_code == 422
    assert "already approved" in locked.text
    assert json.loads(_decision(app, run_id, "weight_grams")["final_value"]) == 100
    assert second.status_code == 200
    assert "Approved" in second.text
    assert "Shopware status: 204" in second.text
    assert "Approve failed" not in second.text
    assert patch_route.call_count == 1
    assert create_route.call_count == 1
    assert _run_row(app, run_id)["approve_state"] == "approved"


def test_shopware_error_on_approve_can_be_retried(tmp_path: Path) -> None:
    responses = [
        httpx.Response(400, text='{"errors":[{"detail":"nope"}]}'),
        httpx.Response(204),
    ]
    with _world(tmp_path, patch_responses=responses, field_set_exists=True) as (
        client,
        app,
        _router,
        _create_route,
        patch_route,
    ):
        run_id, _page = _start_run(client)
        client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        failed = client.post(f"/runs/{run_id}/approve")
        assert failed.status_code == 200
        assert failed.status_code != 500
        assert "Approve failed" in failed.text
        assert "Shopware status: 400" in failed.text
        assert "nope" in failed.text
        assert "Internal Server Error" not in failed.text
        assert _run_row(app, run_id)["approve_state"] == "failed"
        assert _run_row(app, run_id)["approve_status"] == 400
        assert patch_route.call_count == 1

        retried = client.post(f"/runs/{run_id}/approve")

    assert retried.status_code == 200
    assert "Approved" in retried.text
    assert "Shopware status: 204" in retried.text
    assert patch_route.call_count == 2
    assert _run_row(app, run_id)["approve_state"] == "approved"


def test_type_mismatch_is_warned_and_the_value_is_still_written(tmp_path: Path) -> None:
    with _world(
        tmp_path,
        field_set_exists=True,
        mismatch_name="custom_widget_weight_grams",
    ) as (client, app, router, create_route, _patch_route):
        run_id, _page = _start_run(client)
        client.post(f"/runs/{run_id}/fields/weight_grams/accept")
        approved = client.post(f"/runs/{run_id}/approve")

    assert approved.status_code == 200
    assert "Custom field set: exists" in approved.text
    assert "left unchanged" in approved.text
    assert "custom_widget_weight_grams: Shopware type text, schema type int" in approved.text
    assert "weight_grams: 100" in approved.text
    assert not create_route.called
    assert not any(
        call.request.url.path == "/api/custom-field"
        or call.request.url.path.startswith("/api/custom-field/")
        for call in router.calls
    )
    assert json.loads(_run_row(app, run_id)["field_type_mismatches"]) == [
        {
            "name": "custom_widget_weight_grams",
            "shopware_type": "text",
            "schema_type": "int",
        }
    ]
