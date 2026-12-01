"""App-signed tickets and session tokens. Both are HMAC with APP_SECRET."""

import base64
import json
import time
from dataclasses import dataclass

from shopware_app.signing import sign_bytes, signed

TICKET_TTL_SECONDS = 5 * 60
SESSION_TTL_SECONDS = 30 * 60
TICKET_KIND = "ticket"
SESSION_KIND = "session"


class TokenError(Exception):
    """The token is missing, malformed, or signed with a different secret."""


class TokenExpired(TokenError):
    """The signature is valid and the expiry has passed."""

    def __init__(self, shop_id: str | None, product_id: str | None) -> None:
        super().__init__("expired")
        self.shop_id = shop_id
        self.product_id = product_id


@dataclass(frozen=True)
class TokenClaims:
    """The fields carried by a ticket or a session token."""

    kind: str
    shop_id: str
    product_id: str
    exp: int


def issue_token(
    secret: str,
    *,
    kind: str,
    shop_id: str,
    product_id: str,
    ttl_seconds: int,
    now: int | None = None,
) -> str:
    """Return a URL-safe token. now is the current unix time, for tests."""
    current = int(time.time()) if now is None else now
    payload = {
        "exp": current + ttl_seconds,
        "kind": kind,
        "product_id": product_id,
        "shop_id": shop_id,
    }
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return f"{_encode(body)}.{sign_bytes(body, secret)}"


def read_token(
    secret: str,
    token: str,
    *,
    kind: str,
    now: int | None = None,
) -> TokenClaims:
    """Verify kind, signature, and expiry. The product id is taken from the payload."""
    encoded, separator, signature = token.partition(".")
    if not encoded or separator != "." or not signature or "." in signature:
        raise TokenError("malformed")
    try:
        body = _decode(encoded)
    except ValueError as exc:
        raise TokenError("malformed") from exc
    if not signed(body, secret, signature):
        raise TokenError("signature")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise TokenError("malformed") from exc
    if not isinstance(payload, dict):
        raise TokenError("malformed")
    shop_id = payload.get("shop_id")
    product_id = payload.get("product_id")
    exp = payload.get("exp")
    if payload.get("kind") != kind:
        raise TokenError("kind")
    if not isinstance(shop_id, str) or not shop_id:
        raise TokenError("shop")
    if not isinstance(product_id, str) or not product_id:
        raise TokenError("product")
    if not isinstance(exp, int):
        raise TokenError("expiry")
    current = int(time.time()) if now is None else now
    if current >= exp:
        raise TokenExpired(shop_id, product_id)
    return TokenClaims(kind=kind, shop_id=shop_id, product_id=product_id, exp=exp)


def _encode(body: bytes) -> str:
    return base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")


def _decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(encoded + padding)
    except ValueError as exc:
        raise ValueError("token payload is not base64") from exc
