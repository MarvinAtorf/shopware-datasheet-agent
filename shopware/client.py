"""Shopware 6 Admin API client.

Application code may patch products only from the approve endpoint.
The M1 verification script is the sole allowed exception.
"""

from typing import Any

import httpx


class ShopwareError(RuntimeError):
    """Raised when the Admin API returns an error or an unexpected payload."""


class ShopwareClient:
    """OAuth client-credentials client for the Shopware Admin API."""

    def __init__(
        self,
        base_url: str,
        access_key_id: str,
        secret_access_key: str,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._access_key_id = access_key_id
        self._secret_access_key = secret_access_key
        self._owns_http = http is None
        self._http = http or httpx.Client(timeout=30.0)
        self._token: str | None = None

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "ShopwareClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def list_products(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return products with id, product number, name, and custom fields."""
        payload = self._request(
            "POST",
            "/api/search/product",
            {
                "limit": limit,
                "total-count-mode": 1,
            },
        )
        return _entities(payload)

    def read_product_by_number(self, product_number: str) -> dict[str, Any]:
        """Read one product. Raises ShopwareError when the number is unknown."""
        payload = self._request(
            "POST",
            "/api/search/product",
            {
                "limit": 1,
                "filter": [
                    {
                        "type": "equals",
                        "field": "productNumber",
                        "value": product_number,
                    }
                ],
            },
        )
        products = _entities(payload)
        if not products:
            raise ShopwareError(f"No product with product number {product_number}.")
        return products[0]

    def ensure_custom_field_set(self, field_set: dict[str, Any]) -> str:
        """Create the set when its name is absent. Returns 'created' or 'exists'."""
        name = field_set["name"]
        if self._custom_field_set_exists(name):
            return "exists"
        self._request("POST", "/api/custom-field-set", field_set)
        return "created"

    def patch_custom_fields(self, product_id: str, custom_fields: dict[str, Any]) -> None:
        """Patch only customFields. Product name and manufacturer stay untouched."""
        self._request(
            "PATCH",
            f"/api/product/{product_id}",
            {"customFields": custom_fields},
        )

    def _custom_field_set_exists(self, name: str) -> bool:
        payload = self._request(
            "POST",
            "/api/search/custom-field-set",
            {
                "limit": 1,
                "filter": [{"type": "equals", "field": "name", "value": name}],
            },
        )
        return bool(_entities(payload))

    def _authenticate(self) -> str:
        response = self._http.post(
            f"{self.base_url}/api/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self._access_key_id,
                "client_secret": self._secret_access_key,
            },
        )
        _raise_for_status(response)
        body = response.json()
        token = body.get("access_token")
        if not isinstance(token, str) or not token:
            raise ShopwareError("Admin API token response did not contain access_token.")
        self._token = token
        return token

    def _request(self, method: str, path: str, json_body: dict[str, Any] | None) -> Any:
        token = self._token or self._authenticate()
        response = self._send(method, path, json_body, token)
        if response.status_code == 401:
            self._token = None
            token = self._authenticate()
            response = self._send(method, path, json_body, token)
        _raise_for_status(response)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def _send(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None,
        token: str,
    ) -> httpx.Response:
        return self._http.request(
            method,
            f"{self.base_url}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            json=json_body,
        )


def _entities(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ShopwareError("Admin API search response did not contain a data list.")
    entities: list[dict[str, Any]] = []
    for item in payload["data"]:
        if not isinstance(item, dict):
            raise ShopwareError("Admin API search response contained a non-object entity.")
        attributes = item.get("attributes")
        if isinstance(attributes, dict):
            merged = {**attributes, "id": item.get("id") or attributes.get("id")}
            entities.append(merged)
        else:
            entities.append(item)
    return entities


def _raise_for_status(response: httpx.Response) -> None:
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise ShopwareError(
            f"{response.request.method} {response.request.url} failed "
            f"with {response.status_code}: {response.text}"
        ) from exc
