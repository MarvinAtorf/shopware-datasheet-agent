"""HMAC helpers for the Shopware App handshake and shop queries."""

import hashlib
import hmac
import re
from urllib.parse import parse_qsl

# Shopware signs the raw query or body. Do not rebuild a string Shopware sent.
_SHOP_URL = re.compile(r"https?://[^\s;,\"'<>]+$")


def sign_bytes(payload: bytes, secret: str) -> str:
    """Return the hex SHA-256 HMAC of payload."""
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def signed(payload: bytes, secret: str, presented: str | None) -> bool:
    """Return whether presented is the HMAC of payload. Empty input does not match."""
    if not presented:
        return False
    return hmac.compare_digest(sign_bytes(payload, secret), presented)


def registration_proof(shop_id: str, shop_url: str, app_name: str, app_secret: str) -> str:
    """Return the proof Shopware checks: HMAC of shop id, shop URL, and app name."""
    return sign_bytes(f"{shop_id}{shop_url}{app_name}".encode("utf-8"), app_secret)


def acceptable_shop_url(shop_url: str) -> bool:
    """Return whether the URL can be stored and used in frame-ancestors."""
    return _SHOP_URL.fullmatch(shop_url) is not None


def shop_query_signed(raw_query: str, shop_secret: str) -> bool:
    """Return whether shopware-shop-signature matches the other query bytes.

    Shopware's QuerySigner signs the query after it appends its own parameters,
    then adds the signature. The signed bytes are the query with that one
    parameter removed, in the original order. Do not decode or rebuild it.
    """
    signature: str | None = None
    kept: list[str] = []
    for part in raw_query.split("&") if raw_query else []:
        key, separator, value = part.partition("=")
        if key == "shopware-shop-signature" and separator:
            if signature is not None:
                return False
            signature = value
        else:
            kept.append(part)
    return signed("&".join(kept).encode("utf-8"), shop_secret, signature)


def query_values(raw_query: str) -> dict[str, list[str]]:
    """Parse a raw query string, keeping every value of a repeated key."""
    found: dict[str, list[str]] = {}
    for key, value in parse_qsl(raw_query, keep_blank_values=True):
        found.setdefault(key, []).append(value)
    return found


def only(values: list[str] | None) -> str | None:
    """Return the single value, or None when the parameter is missing or repeated."""
    if values is None or len(values) != 1 or values[0] == "":
        return None
    return values[0]
