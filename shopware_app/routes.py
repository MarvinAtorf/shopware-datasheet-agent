"""Registration, confirmation, the action button, and the iframe handoff."""

import json
import time
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response

from shopware_app.config import AppConfig
from shopware_app.framing import apply_iframe_headers
from shopware_app.shops import confirm_shop, generate_shop_secret, get_shop, init_shops, save_pending
from shopware_app.signing import (
    acceptable_shop_url,
    only,
    query_values,
    registration_proof,
    sign_bytes,
    shop_query_signed,
    signed,
)
from shopware_app.tokens import (
    SESSION_KIND,
    SESSION_TTL_SECONDS,
    TICKET_KIND,
    TICKET_TTL_SECONDS,
    TokenError,
    TokenExpired,
    issue_token,
    read_token,
)

# The signed shop query and the ticket are each valid for five minutes.
_SHOP_QUERY_TTL_SECONDS = 5 * 60


def register_protocol(app: FastAPI, config: AppConfig, db_path) -> None:
    """Mount the Shopware server-to-server routes and the iframe handoff."""
    init_shops(db_path)

    @app.get("/app/register")
    def register(request: Request) -> Response:
        raw = _raw_query(request)
        if raw is None or not signed(raw, config.app_secret, request.headers.get("shopware-app-signature")):
            return _unauthorized()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return _unauthorized()
        values = query_values(text)
        shop_id = only(values.get("shop-id"))
        shop_url = only(values.get("shop-url"))
        timestamp = only(values.get("timestamp"))
        if shop_id is None or shop_url is None or timestamp is None:
            return _unauthorized()
        if not acceptable_shop_url(shop_url) or not _fresh(timestamp):
            return _unauthorized()
        shop = get_shop(db_path, shop_id)
        if shop is not None and shop.shop_secret:
            if not signed(raw, shop.shop_secret, request.headers.get("shopware-shop-signature")):
                return _unauthorized()
        secret = generate_shop_secret(
            config.app_secret,
            shop.shop_secret if shop else None,
            shop.pending_shop_secret if shop else None,
        )
        save_pending(db_path, shop_id, shop_url, secret)
        body = {
            "confirmation_url": f"{config.url_internal}/app/confirm",
            "proof": registration_proof(shop_id, shop_url, config.app_name, config.app_secret),
            "secret": secret,
        }
        return Response(
            content=json.dumps(body, separators=(",", ":"), sort_keys=True),
            media_type="application/json",
        )

    @app.post("/app/confirm")
    async def confirm(request: Request) -> Response:
        body = await request.body()
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return _unauthorized()
        if not isinstance(payload, dict):
            return _unauthorized()
        shop_id = payload.get("shopId")
        shop_url = payload.get("shopUrl")
        api_key = payload.get("apiKey")
        secret_key = payload.get("secretKey")
        if not all(isinstance(item, str) and item for item in (shop_id, shop_url, api_key, secret_key)):
            return _unauthorized()
        shop = get_shop(db_path, shop_id)
        if shop is None or not shop.pending_shop_secret or shop.pending_shop_url != shop_url:
            return _unauthorized()
        if not signed(body, shop.pending_shop_secret, request.headers.get("shopware-shop-signature")):
            return _unauthorized()
        previous = request.headers.get("shopware-shop-signature-previous")
        if shop.shop_secret:
            if not signed(body, shop.shop_secret, previous):
                return _unauthorized()
        elif previous:
            return _unauthorized()
        if not confirm_shop(db_path, shop_id, shop_url, api_key, secret_key):
            return _unauthorized()
        return Response(status_code=204)

    @app.post("/app/action/review")
    async def action(request: Request) -> Response:
        body = await request.body()
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return _unauthorized()
        if not isinstance(payload, dict):
            return _unauthorized()
        source = payload.get("source")
        data = payload.get("data")
        if not isinstance(source, dict) or not isinstance(data, dict):
            return _unauthorized()
        shop_id = source.get("shopId")
        if not isinstance(shop_id, str) or not shop_id:
            return _unauthorized()
        shop = get_shop(db_path, shop_id)
        if shop is None or not shop.is_confirmed or not shop.shop_secret or not shop.shop_url:
            return _unauthorized()
        if not signed(body, shop.shop_secret, request.headers.get("shopware-shop-signature")):
            return _unauthorized()
        if source.get("url") != shop.shop_url:
            return _unauthorized()
        product_id = _one_product_id(data)
        if product_id is None:
            return Response(status_code=400)
        ticket = issue_token(
            config.app_secret,
            kind=TICKET_KIND,
            shop_id=shop.shop_id,
            product_id=product_id,
            ttl_seconds=TICKET_TTL_SECONDS,
        )
        timestamp = str(int(time.time()))
        # Shopware's QuerySigner adds shop-id, shop-url, timestamp, and its
        # context parameters, then signs that whole query. A signature in this
        # URL would be removed after being included in the signed bytes.
        unsigned = urlencode(
            [
                ("ticket", ticket),
                ("product-id", product_id),
                ("shop-id", shop.shop_id),
                ("shop-url", shop.shop_url),
                ("timestamp", timestamp),
            ]
        )
        iframe_url = f"{config.url_public}/app/iframe?{unsigned}"
        content = {
            "actionType": "openModal",
            "payload": {"expand": True, "iframeUrl": iframe_url, "size": "large"},
        }
        raw = json.dumps(content, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return Response(
            content=raw,
            media_type="application/json",
            headers={"shopware-app-signature": sign_bytes(raw, shop.shop_secret)},
        )

    @app.get("/app/iframe")
    def iframe(request: Request) -> Response:
        raw = _raw_query(request)
        if raw is None:
            return apply_iframe_headers(_unauthorized(), None)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return apply_iframe_headers(_unauthorized(), None)
        values = query_values(text)
        shop_id = only(values.get("shop-id"))
        shop_url = only(values.get("shop-url"))
        timestamp = only(values.get("timestamp"))
        signature = only(values.get("shopware-shop-signature"))
        ticket = only(values.get("ticket"))
        product_ids = values.get("product-id") or []
        if shop_id is None or shop_url is None or timestamp is None or signature is None:
            return apply_iframe_headers(_unauthorized(), None)
        shop = get_shop(db_path, shop_id)
        if shop is None or not shop.is_confirmed or not shop.shop_secret or shop.shop_url != shop_url:
            return apply_iframe_headers(_unauthorized(), None)
        if not shop_query_signed(text, shop.shop_secret):
            return apply_iframe_headers(_unauthorized(), None)
        if not _fresh(timestamp) or ticket is None or len(product_ids) != 1:
            return apply_iframe_headers(_unauthorized(), shop.shop_url)
        try:
            claims = read_token(config.app_secret, ticket, kind=TICKET_KIND)
        except (TokenError, TokenExpired):
            return apply_iframe_headers(_unauthorized(), shop.shop_url)
        if claims.shop_id != shop.shop_id or product_ids[0] != claims.product_id:
            return apply_iframe_headers(_unauthorized(), shop.shop_url)
        session = issue_token(
            config.app_secret,
            kind=SESSION_KIND,
            shop_id=claims.shop_id,
            product_id=claims.product_id,
            ttl_seconds=SESSION_TTL_SECONDS,
        )
        location = "/app/ui?token=" + quote(session, safe="")
        return apply_iframe_headers(RedirectResponse(location, status_code=303), shop.shop_url)


def _raw_query(request: Request) -> bytes | None:
    raw = request.scope.get("query_string", b"")
    if not isinstance(raw, bytes):
        return None
    return raw


def _fresh(timestamp: str, *, now: int | None = None) -> bool:
    try:
        value = int(timestamp)
    except ValueError:
        return False
    current = int(time.time()) if now is None else now
    return abs(current - value) <= _SHOP_QUERY_TTL_SECONDS


def _one_product_id(data: dict) -> str | None:
    if data.get("entity") != "product" or data.get("action") != "review":
        return None
    ids = data.get("ids")
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str) or not ids[0]:
        return None
    return ids[0]


def _unauthorized() -> Response:
    return Response(status_code=401)
