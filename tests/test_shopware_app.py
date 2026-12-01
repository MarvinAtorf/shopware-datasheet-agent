"""Shopware App handshake, iframe session, and registered-credential approve."""

import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from review.app import create_app
from review.db import insert_run, set_decision
from scripts.render_manifest import render
from shopware.client import ShopwareClient
from shopware_app.config import AppConfig
from shopware_app.signing import registration_proof
from shopware_app.tokens import SESSION_KIND, SESSION_TTL_SECONDS, issue_token, read_token

APP_SECRET = "app-secret"
APP_NAME = "DatasheetAgent"
SHOP_URL = "http://localhost:8080"
API_BASE = "http://shopware.test"
ROOT = Path(__file__).resolve().parents[1]
WIDGET_SCHEMA = """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    unit: g
    description: Weight
"""


class _LLM:
    def extract(self, schema, source_text, model_cls):
        raise AssertionError("The iframe approve test does not extract.")


def _config() -> AppConfig:
    return AppConfig(
        app_name=APP_NAME,
        app_secret=APP_SECRET,
        url_internal="http://app:8000",
        url_public="http://localhost:8000",
        shopware_url=API_BASE,
    )


def _sign(payload: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def _registration_query(shop_id: str, shop_url: str = SHOP_URL) -> str:
    return urlencode(
        [
            ("shop-id", shop_id),
            ("shop-url", shop_url),
            ("timestamp", str(int(time.time()))),
        ]
    )


def _app(tmp_path: Path) -> TestClient:
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    (schema_dir / "widget.yaml").write_text(WIDGET_SCHEMA, encoding="utf-8")

    def reject(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"standalone client was called: {request.method} {request.url}")

    standalone = ShopwareClient(
        "http://standalone.test",
        "env-id",
        "env-secret",
        http=httpx.Client(transport=httpx.MockTransport(reject)),
    )
    app = create_app(
        shopware=standalone,
        llm=_LLM(),
        db_path=tmp_path / "review.sqlite",
        upload_dir=tmp_path / "uploads",
        schema_dir=schema_dir,
        app_config=_config(),
    )
    return TestClient(app)


def _register(
    client: TestClient,
    shop_id: str,
    *,
    shop_url: str = SHOP_URL,
    app_signature: str | None = None,
    shop_secret: str | None = None,
) -> httpx.Response:
    query = _registration_query(shop_id, shop_url)
    raw = query.encode()
    headers = {
        "shopware-app-signature": app_signature
        if app_signature is not None
        else _sign(raw, APP_SECRET)
    }
    if shop_secret is not None:
        headers["shopware-shop-signature"] = _sign(raw, shop_secret)
    return client.get(f"/app/register?{query}", headers=headers)


def _confirm(
    client: TestClient,
    shop_id: str,
    shop_secret: str,
    *,
    api_key: str = "registered-id",
    secret_key: str = "registered-secret",
    signature: str | None = None,
    previous_secret: str | None = None,
    shop_url: str = SHOP_URL,
) -> httpx.Response:
    body = json.dumps(
        {
            "apiKey": api_key,
            "secretKey": secret_key,
            "timestamp": str(int(time.time())),
            "shopUrl": shop_url,
            "shopId": shop_id,
        }
    ).encode()
    headers = {
        "shopware-shop-signature": _sign(body, shop_secret) if signature is None else signature,
        "content-type": "application/json",
    }
    if previous_secret is not None:
        headers["shopware-shop-signature-previous"] = _sign(body, previous_secret)
    return client.post("/app/confirm", content=body, headers=headers)


def _shop_row(client: TestClient, shop_id: str) -> sqlite3.Row | None:
    connection = sqlite3.connect(client.app.state.db_path)  # type: ignore[attr-defined]
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute("SELECT * FROM shops WHERE shop_id = ?", (shop_id,)).fetchone()
    finally:
        connection.close()


def _install(client: TestClient, shop_id: str, api_key: str = "registered-id") -> str:
    registered = _register(client, shop_id)
    assert registered.status_code == 200, registered.text
    body = registered.json()
    assert body["proof"] == registration_proof(shop_id, SHOP_URL, APP_NAME, APP_SECRET)
    assert body["confirmation_url"] == "http://app:8000/app/confirm"
    confirmed = _confirm(client, shop_id, body["secret"], api_key=api_key)
    assert confirmed.status_code == 204, confirmed.text
    return body["secret"]


def _action(client: TestClient, shop_id: str, shop_secret: str, product_id: str) -> httpx.Response:
    body = json.dumps(
        {
            "source": {"url": SHOP_URL, "shopId": shop_id, "appVersion": "1.0.0"},
            "data": {"ids": [product_id], "entity": "product", "action": "review"},
            "meta": {"timestamp": int(time.time()), "reference": "abc", "language": "en-GB"},
        }
    ).encode()
    return client.post(
        "/app/action/review",
        content=body,
        headers={"shopware-shop-signature": _sign(body, shop_secret)},
    )


def _path_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}"


def _with_shop_signature(url: str, shop_secret: str) -> str:
    """Append the signature Shopware's QuerySigner would add to this query."""
    parts = urlsplit(url)
    signature = _sign(parts.query.encode("utf-8"), shop_secret)
    query = f"{parts.query}&shopware-shop-signature={signature}"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _replace_query(url: str, name: str, value: str) -> str:
    parts = urlsplit(url)
    pairs = [(key, value if key == name else current) for key, current in parse_qsl(parts.query)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ""))


def _session_token(client: TestClient, shop_id: str, shop_secret: str, product_id: str) -> str:
    opened = _action(client, shop_id, shop_secret, product_id)
    assert opened.status_code == 200, opened.text
    signed_url = _with_shop_signature(opened.json()["payload"]["iframeUrl"], shop_secret)
    iframe = client.get(_path_of(signed_url), follow_redirects=False)
    assert iframe.status_code == 303, iframe.text
    token = dict(parse_qsl(urlsplit(iframe.headers["location"]).query))["token"]
    claims = read_token(APP_SECRET, token, kind=SESSION_KIND)
    assert claims.product_id == product_id
    assert claims.shop_id == shop_id
    return token


def _store_run(client: TestClient, product_id: str) -> int:
    run = insert_run(
        client.app.state.db_path,  # type: ignore[attr-defined]
        product_id=product_id,
        product_number="SW10001",
        product_name="Demo",
        category="widget",
        model="claude-test",
        input_tokens=1,
        output_tokens=1,
        duration_seconds=0.1,
        pdf_path="sheet.pdf",
        fields=[
            {
                "field_name": "description",
                "position": 0,
                "schema_type": "str",
                "unit": None,
                "status": "generated",
                "proposed_value": "A small widget.",
                "evidence": "",
                "rounding_flag": False,
                "shopware_value": None,
            }
        ],
    )
    set_decision(
        client.app.state.db_path,  # type: ignore[attr-defined]
        run.id,
        "description",
        "accept",
        json.dumps("A small widget."),
    )
    return run.id


def test_registration_proof_and_invalid_signature(tmp_path: Path) -> None:
    client = _app(tmp_path)
    registered = _register(client, "shop-a")
    assert registered.status_code == 200
    assert registered.json()["proof"] == registration_proof("shop-a", SHOP_URL, APP_NAME, APP_SECRET)

    rejected = _register(client, "shop-b", app_signature="0" * 64)
    assert rejected.status_code == 401
    assert _shop_row(client, "shop-b") is None


def test_confirmation_stores_credentials_and_bad_signature_does_not(tmp_path: Path) -> None:
    client = _app(tmp_path)
    registered = _register(client, "shop-a")
    secret = registered.json()["secret"]
    rejected = _confirm(client, "shop-a", secret, signature="0" * 64, api_key="nope")
    assert rejected.status_code == 401
    assert _shop_row(client, "shop-a")["api_key"] is None

    confirmed = _confirm(client, "shop-a", secret, api_key="registered-id", secret_key="registered-secret")
    assert confirmed.status_code == 204
    row = _shop_row(client, "shop-a")
    assert row["api_key"] == "registered-id"
    assert row["secret_key"] == "registered-secret"
    assert row["shop_url"] == SHOP_URL
    assert row["shop_secret"] == secret


def test_wrong_shop_signature_is_rejected(tmp_path: Path) -> None:
    client = _app(tmp_path)
    secret_a = _install(client, "shop-a")
    _install(client, "shop-b", api_key="other-id")
    body = json.dumps(
        {
            "source": {"url": SHOP_URL, "shopId": "shop-a", "appVersion": "1.0.0"},
            "data": {"ids": ["product-1"], "entity": "product", "action": "review"},
        }
    ).encode()
    other = _shop_row(client, "shop-b")
    response = client.post(
        "/app/action/review",
        content=body,
        headers={"shopware-shop-signature": _sign(body, other["shop_secret"])},
    )
    assert response.status_code == 401
    valid = client.post(
        "/app/action/review",
        content=body,
        headers={"shopware-shop-signature": _sign(body, secret_a)},
    )
    assert valid.status_code == 200


def test_action_button_returns_signed_open_modal(tmp_path: Path) -> None:
    client = _app(tmp_path)
    secret = _install(client, "shop-a")
    response = _action(client, "shop-a", secret, "product-1")
    assert response.status_code == 200
    payload = response.json()
    assert payload["actionType"] == "openModal"
    assert payload["payload"]["iframeUrl"].startswith("http://localhost:8000/app/iframe?")
    assert "product-1" in payload["payload"]["iframeUrl"]
    assert response.headers["shopware-app-signature"] == _sign(response.content, secret)


def test_iframe_without_signature_or_token_is_rejected(tmp_path: Path) -> None:
    client = _app(tmp_path)
    _install(client, "shop-a")
    missing = client.get("/app/iframe?shop-id=shop-a")
    assert missing.status_code == 401
    assert missing.headers["referrer-policy"] == "no-referrer"
    no_token = client.get("/app/ui")
    assert no_token.status_code == 401
    assert no_token.headers["referrer-policy"] == "no-referrer"


def test_tampered_product_id_does_not_issue_a_session(tmp_path: Path) -> None:
    client = _app(tmp_path)
    secret = _install(client, "shop-a")
    opened = _action(client, "shop-a", secret, "product-1")
    iframe_url = opened.json()["payload"]["iframeUrl"]
    tampered = _with_shop_signature(_replace_query(iframe_url, "product-id", "product-2"), secret)
    tampered_page = client.get(_path_of(tampered), follow_redirects=False)
    assert tampered_page.status_code == 401
    assert "location" not in tampered_page.headers
    assert tampered_page.headers["referrer-policy"] == "no-referrer"
    assert tampered_page.headers["content-security-policy"] == f"frame-ancestors {SHOP_URL}"


def test_expired_session_token_is_rejected(tmp_path: Path) -> None:
    client = _app(tmp_path)
    _install(client, "shop-a")
    expired = issue_token(
        APP_SECRET,
        kind=SESSION_KIND,
        shop_id="shop-a",
        product_id="product-1",
        ttl_seconds=SESSION_TTL_SECONDS,
        now=1,
    )
    response = client.get("/app/ui", params={"token": expired})
    assert response.status_code == 401
    assert response.headers["referrer-policy"] == "no-referrer"


def test_token_cannot_approve_another_product(tmp_path: Path) -> None:
    client = _app(tmp_path)
    secret = _install(client, "shop-a")
    token = _session_token(client, "shop-a", secret, "product-1")
    run_id = _store_run(client, "product-2")
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{API_BASE}/api/oauth/token").mock(
            return_value=httpx.Response(200, json={"access_token": "tok"})
        )
        router.patch(url__regex=r".*").mock(return_value=httpx.Response(204))
        denied = client.post(
            f"/app/ui/runs/{run_id}/approve?token={token}",
            headers={"X-Datasheet-Token": token, "HX-Request": "true"},
        )
        missing_header = client.post(f"/app/ui/runs/{run_id}/approve?token={token}")
    assert denied.status_code == 401
    assert missing_header.status_code == 401
    assert router.calls.call_count == 0


def test_iframe_approve_uses_registered_credentials_and_shopware_url(tmp_path: Path) -> None:
    client = _app(tmp_path)
    secret = _install(client, "shop-a")
    token = _session_token(client, "shop-a", secret, "product-1")
    run_id = _store_run(client, "product-1")
    with respx.mock(assert_all_called=False) as router:
        token_route = router.post(f"{API_BASE}/api/oauth/token").mock(
            return_value=httpx.Response(200, json={"access_token": "tok"})
        )
        patch_route = router.patch(f"{API_BASE}/api/product/product-1").mock(
            return_value=httpx.Response(204)
        )
        approved = client.post(
            f"/app/ui/runs/{run_id}/approve?token={token}",
            headers={"X-Datasheet-Token": token, "HX-Request": "true"},
            follow_redirects=False,
        )
    assert approved.status_code == 303
    assert token_route.called
    sent = token_route.calls[0].request.content.decode()
    assert "client_id=registered-id" in sent
    assert "client_secret=registered-secret" in sent
    assert "env-id" not in sent
    assert patch_route.called
    assert all(call.request.url.host == "shopware.test" for call in router.calls)
    assert SHOP_URL not in "".join(str(call.request.url) for call in router.calls)


def test_iframe_page_sets_framing_headers_and_hides_search(tmp_path: Path) -> None:
    client = _app(tmp_path)
    _install(client, "shop-a")
    token = issue_token(
        APP_SECRET,
        kind=SESSION_KIND,
        shop_id="shop-a",
        product_id="product-1",
        ttl_seconds=SESSION_TTL_SECONDS,
    )
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{API_BASE}/api/oauth/token").mock(
            return_value=httpx.Response(200, json={"access_token": "tok"})
        )
        router.post(f"{API_BASE}/api/search/product").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "product-1",
                            "productNumber": "SWDEMO10001",
                            "name": "Demo press",
                        }
                    ]
                },
            )
        )
        page = client.get("/app/ui", params={"token": token})
    assert page.status_code == 200, page.text
    assert "SWDEMO10001" in page.text
    assert "Product number or name" not in page.text
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["content-security-policy"] == f"frame-ancestors {SHOP_URL}"
    assert "X-Datasheet-Token" in page.text

    standalone = client.get("/")
    assert standalone.status_code == 200
    assert "Product number or name" in standalone.text
    assert "referrer-policy" not in standalone.headers
    assert "content-security-policy" not in standalone.headers


def test_render_manifest_and_gitignore(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    secret = "ab" * 32
    env_path.write_text(
        f"APP_SECRET={secret}\nAPP_URL_INTERNAL=http://app:8000\n",
        encoding="utf-8",
    )
    template = tmp_path / "manifest.xml"
    template.write_text(
        "<secret>__APP_SECRET__</secret><url>__APP_URL_INTERNAL__/app/register</url>\n",
        encoding="utf-8",
    )
    output = tmp_path / "build" / "manifest.xml"
    render(env_path, template, output)
    rendered = output.read_text(encoding="utf-8")
    assert secret in rendered
    assert "__APP_SECRET__" not in rendered
    assert "http://app:8000/app/register" in rendered
    assert "build/" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_render_manifest_rejects_a_non_hex_secret(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "APP_SECRET=not hex!\nAPP_URL_INTERNAL=http://app:8000\n",
        encoding="utf-8",
    )
    template = tmp_path / "manifest.xml"
    template.write_text("__APP_SECRET____APP_URL_INTERNAL__", encoding="utf-8")
    with pytest.raises(ValueError, match="APP_SECRET"):
        render(env_path, template, tmp_path / "out.xml")
