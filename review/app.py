"""FastAPI review UI.

The approve route is the only application code that patches a product.
"""

import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from core.schema import SchemaError, load_category_schema
from extraction.anthropic import AnthropicClient, ExtractionError

# Haiku 5.5 matched Sonnet 5.5 on field accuracy in the coffee_machine evals
# (evals/report.md) at about 1/18 of the cost, so the review app uses it by default.
REVIEW_MODEL = "claude-haiku-5-5"
from extraction.evidence import assess_fields
from extraction.pipeline import extract_datasheet
from extraction.result import ExtractionResult
from ingest.pdf import IngestError, extract_text
from review.db import (
    FieldDecision,
    Run,
    get_field,
    get_run,
    init_db,
    insert_run,
    list_fields,
    record_approve,
    set_decision,
)
from review.decisions import (
    EditError,
    accept_error,
    build_patch,
    format_value,
    parse_edited_value,
    written_fields,
)
from shopware.client import FieldTypeMismatch, ShopwareClient, ShopwareError
from shopware.mapping import build_custom_field_set, mapped_fields
from shopware_app.config import AppConfig
from shopware_app.framing import apply_iframe_headers
from shopware_app.routes import register_protocol
from shopware_app.session import AuthFailure, Session, authenticate

REVIEW_DIR = Path(__file__).resolve().parent
UI_PREFIX = "/app/ui"
_REQUIRED_ENV = (
    "ANTHROPIC_API_KEY",
    "SHOPWARE_URL",
    "SHOPWARE_ACCESS_KEY_ID",
    "SHOPWARE_SECRET_ACCESS_KEY",
    "APP_NAME",
    "APP_SECRET",
    "APP_URL_INTERNAL",
    "APP_URL_PUBLIC",
)
_DECISION_LABELS = {"accept": "accepted", "reject": "rejected", "edit": "edited"}


class ReviewError(ValueError):
    """A message that is shown on the page instead of a server error."""


@dataclass
class _Page:
    """The Shopware client and, in the iframe, the session for one request."""

    client: ShopwareClient
    session: Session | None = None
    owns_client: bool = False

    @property
    def embedded(self) -> bool:
        return self.session is not None

    @property
    def token(self) -> str | None:
        return None if self.session is None else self.session.token

    @property
    def prefix(self) -> str:
        return UI_PREFIX if self.session is not None else ""


def path_for(path: str, token: str | None = None, prefix: str = "") -> str:
    """Return a review URL. The iframe prefix and session token are omitted when absent."""
    base = f"{prefix}{path}" if prefix else path
    if not token:
        return base
    return f"{base}?token={quote(token, safe='')}"


def _is_iframe_path(path: str) -> bool:
    return path == "/app/iframe" or path == UI_PREFIX or path.startswith(f"{UI_PREFIX}/")


class LLMClient(Protocol):
    """The extract method used by the datasheet pipeline."""

    def extract(
        self,
        schema: dict[str, Any],
        source_text: str,
        model_cls: type[BaseModel],
    ) -> ExtractionResult:
        """Return one validated extraction."""


def create_app(
    *,
    shopware: ShopwareClient,
    llm: LLMClient,
    db_path: Path,
    upload_dir: Path,
    schema_dir: Path,
    app_config: AppConfig | None = None,
) -> FastAPI:
    """Build the review app. Tests pass the Shopware and LLM clients in.

    app_config mounts the Shopware App routes. Without it, only the
    standalone review UI is available.
    """
    app = FastAPI()
    app.state.db_path = db_path
    app.state.upload_dir = upload_dir
    app.state.schema_dir = schema_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_db(db_path)
    templates = Jinja2Templates(directory=REVIEW_DIR / "templates")
    templates.env.globals["path_for"] = path_for

    @app.middleware("http")
    async def iframe_headers(request: Request, call_next):
        response = await call_next(request)
        if _is_iframe_path(request.url.path) and "referrer-policy" not in response.headers:
            apply_iframe_headers(response, None)
        return response

    def render(
        request: Request,
        name: str,
        context: dict[str, Any],
        status_code: int = 200,
        page: _Page | None = None,
    ):
        current = page or _Page(client=shopware)
        merged = {
            "embedded": current.embedded,
            "token": current.token,
            "prefix": current.prefix,
            **context,
        }
        return templates.TemplateResponse(request, name, merged, status_code=status_code)

    def start_page(
        request: Request,
        page: _Page,
        error: str | None = None,
        status_code: int = 200,
    ):
        try:
            categories = list_categories(schema_dir)
            schema_error = None
        except SchemaError as exc:
            categories = []
            schema_error = str(exc)
        shown = error or schema_error
        code = status_code if error else (400 if schema_error else status_code)
        context: dict[str, Any] = {"categories": categories, "error": shown}
        if page.session is not None:
            context["product_id"] = page.session.product_id
            try:
                product = page.client.read_product(page.session.product_id)
            except ShopwareError as exc:
                context["product_number"] = ""
                context["product_name"] = ""
                if shown is None:
                    context["error"] = str(exc)
                    code = 400
            else:
                context["product_number"] = str(product.get("productNumber") or "")
                context["product_name"] = str(product.get("name") or "")
        return render(request, "start.html", context, code, page)

    def row_response(
        request: Request,
        field: FieldDecision,
        page: _Page,
        *,
        error: str | None = None,
        edit_value: str | None = None,
        status_code: int = 200,
    ):
        return render(
            request,
            "field_row.html",
            {
                "row": _row_view(
                    field,
                    error=error,
                    edit_value=edit_value,
                    long=_field_is_long(schema_dir, db_path, field),
                )
            },
            status_code,
            page,
        )

    def review_page(request: Request, run: Run, page: _Page):
        return render(request, "review.html", _review_context(db_path, schema_dir, run), page=page)

    def create_run(
        request: Request,
        page: _Page,
        product_id: str,
        category: str,
        datasheet: UploadFile | None,
    ):
        if page.session is not None:
            product_id = page.session.product_id
        else:
            product_id = product_id.strip()
        category = category.strip()
        if not product_id:
            return start_page(request, page, "Select a product.", status_code=400)
        if not category:
            return start_page(request, page, "Select a category.", status_code=400)
        try:
            schema_path, schema = resolve_schema(schema_dir, category)
        except SchemaError as exc:
            return start_page(request, page, str(exc), status_code=400)
        try:
            pdf_path = _store_pdf(datasheet, upload_dir)
        except ReviewError as exc:
            return start_page(request, page, str(exc), status_code=400)
        try:
            result = extract_datasheet(pdf_path, schema_path, llm)
            source_text = extract_text(pdf_path)
            assessments = assess_fields(schema, source_text, result.extraction)
            product = page.client.read_product(product_id)
        except (IngestError, ExtractionError, ShopwareError, SchemaError) as exc:
            pdf_path.unlink(missing_ok=True)
            return start_page(request, page, str(exc), status_code=400)
        if page.session is not None:
            resolved_id = page.session.product_id
        else:
            resolved_id = product.get("id")
            if not isinstance(resolved_id, str) or not resolved_id:
                resolved_id = product_id
        run = insert_run(
            db_path,
            product_id=resolved_id,
            product_number=str(product.get("productNumber") or ""),
            product_name=str(product.get("name") or ""),
            category=schema["category"],
            model=result.usage.model,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            duration_seconds=result.usage.duration_seconds,
            pdf_path=str(pdf_path),
            fields=_field_records(schema, result.extraction, assessments, product),
        )
        return review_page(request, run, page)

    def show_run(request: Request, page: _Page, run_id: int):
        run = _require_run(db_path, run_id)
        return review_page(request, run, page)

    def accept_field(request: Request, page: _Page, run_id: int, field_name: str):
        run, field = _require_field(db_path, run_id, field_name)
        locked = _locked_row(request, run, field, row_response, page)
        if locked is not None:
            return locked
        message = accept_error(field.status)
        if message is not None:
            return row_response(request, field, page, error=message, status_code=422)
        set_decision(
            db_path,
            run_id,
            field_name,
            "accept",
            json.dumps(field.proposed_value, ensure_ascii=False),
        )
        return row_response(request, _require_field(db_path, run_id, field_name)[1], page)

    def reject_field(request: Request, page: _Page, run_id: int, field_name: str):
        run, field = _require_field(db_path, run_id, field_name)
        locked = _locked_row(request, run, field, row_response, page)
        if locked is not None:
            return locked
        set_decision(db_path, run_id, field_name, "reject", None)
        return row_response(request, _require_field(db_path, run_id, field_name)[1], page)

    def edit_field(
        request: Request,
        page: _Page,
        run_id: int,
        field_name: str,
        value: str,
    ):
        run, field = _require_field(db_path, run_id, field_name)
        locked = _locked_row(request, run, field, row_response, page)
        if locked is not None:
            return locked
        try:
            parsed = parse_edited_value(field.schema_type, value)
        except EditError as exc:
            return row_response(
                request,
                field,
                page,
                error=str(exc),
                edit_value=value,
                status_code=422,
            )
        set_decision(
            db_path,
            run_id,
            field_name,
            "edit",
            json.dumps(parsed, ensure_ascii=False),
        )
        return row_response(request, _require_field(db_path, run_id, field_name)[1], page)

    def approve(page: _Page, run_id: int) -> Response:
        run = _require_run(db_path, run_id)
        if page.session is not None and run.product_id != page.session.product_id:
            return Response(status_code=401)
        if run.approve_state == "approved":
            return _result_redirect(run_id, page)
        try:
            _, schema = resolve_schema(schema_dir, run.category)
        except SchemaError as exc:
            record_approve(
                db_path,
                run_id,
                state="failed",
                payload_json=None,
                status_code=None,
                body=str(exc),
                field_set_outcome=None,
            )
            return _result_redirect(run_id, page)
        payload = build_patch(schema, list_fields(db_path, run_id))
        payload_json = json.dumps(payload, ensure_ascii=False)
        outcome: str | None = None
        mismatches: tuple[FieldTypeMismatch, ...] = ()
        try:
            if "customFields" in payload:
                sync = page.client.ensure_custom_field_set(build_custom_field_set(schema))
                outcome = sync.outcome
                mismatches = sync.mismatches
            if payload:
                response = page.client.patch_product(run.product_id, payload)
                status_code: int | None = response.status_code
                body = response.body
            else:
                status_code = None
                body = ""
        except ShopwareError as exc:
            record_approve(
                db_path,
                run_id,
                state="failed",
                payload_json=payload_json,
                status_code=exc.status_code,
                body=exc.body if exc.body is not None else str(exc),
                field_set_outcome=outcome,
                field_type_mismatches=mismatches,
            )
            return _result_redirect(run_id, page)
        record_approve(
            db_path,
            run_id,
            state="approved",
            payload_json=payload_json,
            status_code=status_code,
            body=body,
            field_set_outcome=outcome,
            field_type_mismatches=mismatches,
        )
        return _result_redirect(run_id, page)

    def result(request: Request, page: _Page, run_id: int):
        run = _require_run(db_path, run_id)
        written: list[dict[str, Any]] = []
        if run.approve_state == "approved" and run.approve_payload:
            loaded = json.loads(run.approve_payload)
            payload = loaded if isinstance(loaded, dict) else {}
            try:
                _, schema = resolve_schema(schema_dir, run.category)
            except SchemaError:
                schema = None
            if schema is not None:
                written = written_fields(schema, payload)
        return render(request, "result.html", {"run": run, "written": written}, page=page)

    def mount(prefix: str, embedded: bool) -> None:
        tag = "embed" if embedded else "standalone"

        def open_page(request: Request) -> _Page | Response:
            if not embedded:
                return _Page(client=shopware)
            if app_config is None:
                return Response(status_code=401)
            try:
                session = authenticate(request, app_config, db_path)
            except AuthFailure as failure:
                return apply_iframe_headers(Response(status_code=401), failure.shop_url)
            client = ShopwareClient(app_config.shopware_url, session.api_key, session.secret_key)
            return _Page(client=client, session=session, owns_client=True)

        def call(request: Request, handler):
            opened = open_page(request)
            if isinstance(opened, Response):
                return opened
            try:
                try:
                    response: Response = handler(opened)
                except HTTPException as exc:
                    response = JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
            finally:
                if opened.owns_client:
                    opened.client.close()
            if opened.session is None:
                return response
            return apply_iframe_headers(response, opened.session.shop_url)

        @app.get(prefix or "/", name=f"index-{tag}")
        def index(request: Request):
            return call(request, lambda page: start_page(request, page))

        @app.post(f"{prefix}/runs", name=f"create-run-{tag}")
        def create_run_route(
            request: Request,
            product_id: str = Form(""),
            category: str = Form(""),
            datasheet: UploadFile | None = File(None),
        ):
            return call(
                request,
                lambda page: create_run(request, page, product_id, category, datasheet),
            )

        @app.get(f"{prefix}/runs/{{run_id}}", name=f"show-run-{tag}")
        def show_run_route(request: Request, run_id: int):
            return call(request, lambda page: show_run(request, page, run_id))

        @app.post(f"{prefix}/runs/{{run_id}}/fields/{{field_name}}/accept", name=f"accept-{tag}")
        def accept_route(request: Request, run_id: int, field_name: str):
            return call(request, lambda page: accept_field(request, page, run_id, field_name))

        @app.post(f"{prefix}/runs/{{run_id}}/fields/{{field_name}}/reject", name=f"reject-{tag}")
        def reject_route(request: Request, run_id: int, field_name: str):
            return call(request, lambda page: reject_field(request, page, run_id, field_name))

        @app.post(f"{prefix}/runs/{{run_id}}/fields/{{field_name}}/edit", name=f"edit-{tag}")
        def edit_route(
            request: Request,
            run_id: int,
            field_name: str,
            value: str = Form(""),
        ):
            return call(request, lambda page: edit_field(request, page, run_id, field_name, value))

        @app.post(f"{prefix}/runs/{{run_id}}/approve", name=f"approve-{tag}")
        def approve_route(request: Request, run_id: int):
            return call(request, lambda page: approve(page, run_id))

        @app.get(f"{prefix}/runs/{{run_id}}/result", name=f"result-{tag}")
        def result_route(request: Request, run_id: int):
            return call(request, lambda page: result(request, page, run_id))

    @app.get("/products")
    def products(request: Request, q: str = ""):
        query = q.strip()
        if not query:
            return render(
                request,
                "product_results.html",
                {"products": [], "hint": "Enter a product number or name.", "error": None},
            )
        try:
            found = shopware.search_products(query)
        except ShopwareError as exc:
            return render(
                request,
                "product_results.html",
                {"products": [], "hint": None, "error": str(exc)},
            )
        return render(
            request,
            "product_results.html",
            {"products": found, "hint": None, "error": None},
        )

    mount("", False)
    if app_config is not None:
        register_protocol(app, app_config, db_path)
        mount(UI_PREFIX, True)

    app.mount("/static", StaticFiles(directory=REVIEW_DIR / "static"), name="static")
    return app


def create_app_from_env() -> FastAPI:
    """Build the app from the environment.

    Reads ANTHROPIC_API_KEY, SHOPWARE_URL, SHOPWARE_ACCESS_KEY_ID,
    SHOPWARE_SECRET_ACCESS_KEY, APP_NAME, APP_SECRET, APP_URL_INTERNAL,
    and APP_URL_PUBLIC. EXTRACTION_MODEL is optional and defaults to
    REVIEW_MODEL. Does not read SHOPWARE_DEMO_PRODUCT_NUMBER.
    """
    missing = [name for name in _REQUIRED_ENV if not os.environ.get(name, "").strip()]
    if missing:
        raise RuntimeError("Missing environment variables: " + ", ".join(missing))
    root = Path(__file__).resolve().parents[1]
    shopware_url = os.environ["SHOPWARE_URL"].strip()
    return create_app(
        shopware=ShopwareClient(
            shopware_url,
            os.environ["SHOPWARE_ACCESS_KEY_ID"].strip(),
            os.environ["SHOPWARE_SECRET_ACCESS_KEY"].strip(),
        ),
        llm=AnthropicClient(
            os.environ["ANTHROPIC_API_KEY"].strip(),
            model=os.environ.get("EXTRACTION_MODEL", "").strip() or REVIEW_MODEL,
        ),
        db_path=root / "data" / "review.sqlite",
        upload_dir=root / "uploads",
        schema_dir=root / "schemas",
        app_config=AppConfig(
            app_name=os.environ["APP_NAME"].strip(),
            app_secret=os.environ["APP_SECRET"].strip(),
            url_internal=os.environ["APP_URL_INTERNAL"].strip().rstrip("/"),
            url_public=os.environ["APP_URL_PUBLIC"].strip().rstrip("/"),
            shopware_url=shopware_url.rstrip("/"),
        ),
    )


def list_categories(schema_dir: Path) -> list[dict[str, str]]:
    """Return category id and label for every schema file, sorted by label."""
    items = [
        {"category": schema["category"], "label": schema["label"]}
        for _, schema in _load_schemas(schema_dir)
    ]
    items.sort(key=lambda item: item["label"].casefold())
    return items


def resolve_schema(schema_dir: Path, category: str) -> tuple[Path, dict[str, Any]]:
    """Return the schema file whose category id matches."""
    for path, schema in _load_schemas(schema_dir):
        if schema["category"] == category:
            return path, schema
    raise SchemaError(f"Unknown category {category!r}.")


def _load_schemas(schema_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    loaded: list[tuple[Path, dict[str, Any]]] = []
    seen: dict[str, Path] = {}
    if not schema_dir.is_dir():
        raise SchemaError(f"Schema directory {schema_dir} does not exist.")
    for path in sorted(schema_dir.glob("*.yaml")):
        schema = load_category_schema(path)
        category = schema["category"]
        if category in seen:
            raise SchemaError(
                f"Category {category!r} is defined in both {seen[category].name} and {path.name}."
            )
        seen[category] = path
        loaded.append((path, schema))
    return loaded


def _store_pdf(upload: UploadFile | None, upload_dir: Path) -> Path:
    if upload is None:
        raise ReviewError("Upload a PDF.")
    filename = upload.filename or ""
    content_type = (upload.content_type or "").lower()
    if not (filename.lower().endswith(".pdf") or content_type == "application/pdf"):
        raise ReviewError("Upload a PDF.")
    upload.file.seek(0)
    data = upload.file.read()
    if not data:
        raise ReviewError("Upload a PDF.")
    path = upload_dir / f"{uuid.uuid4().hex}.pdf"
    path.write_bytes(data)
    return path


def _field_records(
    schema: dict[str, Any],
    extraction: BaseModel,
    assessments: dict[str, Any],
    product: dict[str, Any],
) -> list[dict[str, Any]]:
    records = []
    for position, field_def in enumerate(schema["fields"]):
        name = field_def["name"]
        extracted = getattr(extraction, name)
        assessment = assessments[name]
        records.append(
            {
                "field_name": name,
                "position": position,
                "schema_type": field_def["type"],
                "unit": field_def.get("unit") or None,
                "status": assessment.status,
                "proposed_value": extracted.value,
                "evidence": extracted.evidence,
                "rounding_flag": assessment.rounding_flag,
                "shopware_value": _shopware_value(product, schema, name),
            }
        )
    return records


def _shopware_value(product: dict[str, Any], schema: dict[str, Any], field_name: str) -> Any:
    if field_name == "description":
        return product.get("description")
    technical = {item["name"]: item["technical_name"] for item in mapped_fields(schema)}
    custom = product.get("customFields") or {}
    if not isinstance(custom, dict):
        return None
    return custom.get(technical[field_name])


def _review_context(db_path: Path, schema_dir: Path, run: Run) -> dict[str, Any]:
    return {
        "run": run,
        "rows": [
            _row_view(field, long=_field_is_long(schema_dir, db_path, field))
            for field in list_fields(db_path, run.id)
        ],
        "duration_display": f"{run.duration_seconds:.2f}",
    }


def _field_is_long(schema_dir: Path, db_path: Path, field: FieldDecision) -> bool:
    """True when the loaded schema marks this field as long text."""
    run = get_run(db_path, field.run_id)
    if run is None:
        return False
    try:
        _path, schema = resolve_schema(schema_dir, run.category)
    except SchemaError:
        return False
    match = next((item for item in schema["fields"] if item["name"] == field.field_name), None)
    return bool(match and match.get("long") is True)


def _row_view(
    field: FieldDecision,
    *,
    error: str | None = None,
    edit_value: str | None = None,
    long: bool = False,
) -> dict[str, Any]:
    if edit_value is None:
        if field.decision in {"accept", "edit"} and field.final_value is not None:
            edit_value = format_value(field.final_value)
        elif field.proposed_value is not None:
            edit_value = format_value(field.proposed_value)
        else:
            edit_value = ""
    final_display = None
    if field.decision in {"accept", "edit"} and field.final_value is not None:
        final_display = format_value(field.final_value)
    return {
        "run_id": field.run_id,
        "field_name": field.field_name,
        "status": field.status,
        "unit": field.unit,
        "evidence": field.evidence,
        "rounding_flag": field.rounding_flag,
        "proposed_display": format_value(field.proposed_value),
        "shopware_display": format_value(field.shopware_value),
        "final_display": final_display,
        "decision": field.decision or "",
        "decision_label": _DECISION_LABELS.get(field.decision or "", ""),
        "show_accept": accept_error(field.status) is None,
        "edit_value": edit_value,
        "error": error,
        "long": long,
    }


def _require_run(db_path: Path, run_id: int) -> Run:
    run = get_run(db_path, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run


def _require_field(db_path: Path, run_id: int, field_name: str) -> tuple[Run, FieldDecision]:
    run = _require_run(db_path, run_id)
    field = get_field(db_path, run_id, field_name)
    if field is None:
        raise HTTPException(status_code=404, detail="Field not found.")
    return run, field


def _locked_row(request: Request, run: Run, field: FieldDecision, row_response: Any, page: _Page):
    if run.approve_state != "approved":
        return None
    return row_response(
        request,
        field,
        page,
        error="This run is already approved.",
        status_code=422,
    )


def _result_redirect(run_id: int, page: _Page) -> RedirectResponse:
    return RedirectResponse(
        url=path_for(f"/runs/{run_id}/result", page.token, page.prefix),
        status_code=303,
    )
