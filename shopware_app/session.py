"""Session tokens for the iframe review UI. No cookies."""

import hmac
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request

from shopware_app.config import AppConfig
from shopware_app.shops import Shop, get_shop
from shopware_app.tokens import SESSION_KIND, TokenError, TokenExpired, read_token


class AuthFailure(Exception):
    """The iframe request has no usable session. shop_url is set when it is known."""

    def __init__(self, shop_url: str | None = None) -> None:
        super().__init__("unauthorized")
        self.shop_url = shop_url


@dataclass(frozen=True)
class Session:
    """A verified session. product_id comes from the token, not from the form."""

    shop_id: str
    shop_url: str
    product_id: str
    token: str
    api_key: str
    secret_key: str


def authenticate(request: Request, config: AppConfig, db_path: Path) -> Session:
    """Verify the URL token. Mutations and HTMX requests must repeat it in the header."""
    query_token = request.query_params.get("token")
    if not query_token:
        raise AuthFailure()
    try:
        claims = read_token(config.app_secret, query_token, kind=SESSION_KIND)
    except TokenExpired as exc:
        raise AuthFailure(_shop_url(db_path, exc.shop_id)) from exc
    except TokenError as exc:
        raise AuthFailure() from exc
    header_required = request.method != "GET" or request.headers.get("hx-request") == "true"
    if header_required:
        header_token = request.headers.get("x-datasheet-token")
        if not header_token or not hmac.compare_digest(header_token, query_token):
            raise AuthFailure(_shop_url(db_path, claims.shop_id))
    shop = get_shop(db_path, claims.shop_id)
    if shop is None or not shop.is_confirmed or not shop.shop_url:
        raise AuthFailure(shop.shop_url if shop else None)
    if not shop.api_key or not shop.secret_key:
        raise AuthFailure(shop.shop_url)
    return Session(
        shop_id=shop.shop_id,
        shop_url=shop.shop_url,
        product_id=claims.product_id,
        token=query_token,
        api_key=shop.api_key,
        secret_key=shop.secret_key,
    )


def _shop_url(db_path: Path, shop_id: str | None) -> str | None:
    if not shop_id:
        return None
    shop: Shop | None = get_shop(db_path, shop_id)
    if shop is None:
        return None
    return shop.shop_url
