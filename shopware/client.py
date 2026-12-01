"""Shopware 6 Admin API client.

Application code may patch products only from the approve endpoint.
The M1 verification script is the sole allowed exception.
"""

from dataclasses import dataclass
from typing import Any

import httpx

# Scalar product fields the review UI reads. Omitting `includes` can drop description.
_PRODUCT_FIELDS = ["id", "productNumber", "name", "description", "customFields"]


class ShopwareError(RuntimeError):
    """Raised when the Admin API returns an error or an unexpected payload."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        body: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


@dataclass(frozen=True)
class ShopwareResponse:
    """Status code and raw body from one product patch."""

    status_code: int
    body: str


@dataclass(frozen=True)
class FieldTypeMismatch:
    """An existing custom field whose stored type differs from the schema.

    schema_type is the type the schema mapping would write (text, int,
    float, or bool). The Shopware type is left as it is.
    """

    name: str
    shopware_type: str
    schema_type: str


@dataclass(frozen=True)
class FieldSetSync:
    """Result of creating a custom field set or aligning it with the schema."""

    outcome: str
    mismatches: tuple[FieldTypeMismatch, ...] = ()


# Shopware search pages are 1-based. A category set is far smaller than one page.
_CUSTOM_FIELD_PAGE = 500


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

    def search_products(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Return products whose number or name contains the query."""
        payload = self._request(
            "POST",
            "/api/search/product",
            {
                "limit": limit,
                "filter": [
                    {
                        "type": "multi",
                        "operator": "or",
                        "queries": [
                            {"type": "contains", "field": "productNumber", "value": query},
                            {"type": "contains", "field": "name", "value": query},
                        ],
                    }
                ],
                "includes": {"product": _PRODUCT_FIELDS},
            },
        )
        return _entities(payload)

    def read_product(self, product_id: str) -> dict[str, Any]:
        """Read one product by id. Raises ShopwareError when the id is unknown."""
        payload = self._request(
            "POST",
            "/api/search/product",
            {
                "limit": 1,
                "ids": [product_id],
                "includes": {"product": _PRODUCT_FIELDS},
            },
        )
        products = _entities(payload)
        if not products:
            raise ShopwareError(f"No product with id {product_id}.")
        return products[0]

    def patch_product(self, product_id: str, payload: dict[str, Any]) -> ShopwareResponse:
        """Patch a product and return the Admin API status and body.

        Only the review approve route may call this.
        """
        response = self._authorized("PATCH", f"/api/product/{product_id}", payload)
        _raise_for_status(response)
        return ShopwareResponse(status_code=response.status_code, body=response.text)

    def ensure_custom_field_set(self, field_set: dict[str, Any]) -> FieldSetSync:
        """Create the set, or add schema fields that it does not have yet.

        An existing field keeps its Shopware type. A differing type is
        returned in mismatches and is not written. customFieldPosition is
        patched when the schema order differs. outcome is created, updated,
        or exists.
        """
        name = field_set["name"]
        existing = self._find_custom_field_set(name)
        if existing is None:
            self._request("POST", "/api/custom-field-set", field_set)
            return FieldSetSync("created")
        set_id = existing.get("id")
        if not isinstance(set_id, str) or not set_id:
            raise ShopwareError(f"Custom field set {name} has no id.")
        desired = field_set.get("customFields") or []
        if not isinstance(desired, list):
            raise ShopwareError("customFields must be a list.")
        return self._sync_custom_fields(set_id, desired)

    def patch_custom_fields(self, product_id: str, custom_fields: dict[str, Any]) -> None:
        """Patch only customFields. Product name and manufacturer stay untouched."""
        self._request(
            "PATCH",
            f"/api/product/{product_id}",
            {"customFields": custom_fields},
        )

    def _find_custom_field_set(self, name: str) -> dict[str, Any] | None:
        payload = self._request(
            "POST",
            "/api/search/custom-field-set",
            {
                "limit": 1,
                "filter": [{"type": "equals", "field": "name", "value": name}],
            },
        )
        found = _entities(payload)
        if not found:
            return None
        return found[0]

    def _custom_fields_in_set(self, set_id: str) -> list[dict[str, Any]]:
        fields: list[dict[str, Any]] = []
        page = 1
        while True:
            payload = self._request(
                "POST",
                "/api/search/custom-field",
                {
                    "limit": _CUSTOM_FIELD_PAGE,
                    "page": page,
                    "filter": [
                        {
                            "type": "equals",
                            "field": "customFieldSetId",
                            "value": set_id,
                        }
                    ],
                },
            )
            batch = _entities(payload)
            fields.extend(batch)
            if len(batch) < _CUSTOM_FIELD_PAGE:
                break
            page += 1
        return fields

    def _sync_custom_fields(self, set_id: str, desired: list[Any]) -> FieldSetSync:
        current_by_name: dict[str, dict[str, Any]] = {}
        for field in self._custom_fields_in_set(set_id):
            field_name = field.get("name")
            if isinstance(field_name, str):
                current_by_name[field_name] = field
        changed = False
        mismatches: list[FieldTypeMismatch] = []
        for spec in desired:
            if not isinstance(spec, dict):
                raise ShopwareError("A custom field payload must be an object.")
            name = spec.get("name")
            if not isinstance(name, str) or not name:
                raise ShopwareError("A custom field payload is missing its name.")
            current = current_by_name.get(name)
            if current is None:
                self._request(
                    "POST",
                    "/api/custom-field",
                    {**spec, "customFieldSetId": set_id},
                )
                changed = True
                continue
            schema_type = spec.get("type")
            shopware_type = current.get("type")
            if schema_type != shopware_type:
                mismatches.append(
                    FieldTypeMismatch(
                        name=name,
                        shopware_type=_type_text(shopware_type),
                        schema_type=_type_text(schema_type),
                    )
                )
            if _position_changed(current, spec):
                self._patch_field_position(name, current, spec)
                changed = True
        outcome = "updated" if changed else "exists"
        return FieldSetSync(outcome, tuple(mismatches))

    def _patch_field_position(
        self,
        name: str,
        current: dict[str, Any],
        spec: dict[str, Any],
    ) -> None:
        field_id = current.get("id")
        if not isinstance(field_id, str) or not field_id:
            raise ShopwareError(f"Custom field {name} has no id.")
        config = current.get("config")
        merged = dict(config) if isinstance(config, dict) else {}
        desired = spec.get("config")
        if isinstance(desired, dict):
            merged["customFieldPosition"] = desired.get("customFieldPosition")
        self._request("PATCH", f"/api/custom-field/{field_id}", {"config": merged})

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
        response = self._authorized(method, path, json_body)
        _raise_for_status(response)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def _authorized(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None,
    ) -> httpx.Response:
        token = self._token or self._authenticate()
        response = self._send(method, path, json_body, token)
        if response.status_code == 401:
            self._token = None
            token = self._authenticate()
            response = self._send(method, path, json_body, token)
        return response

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


def _position_changed(current: dict[str, Any], spec: dict[str, Any]) -> bool:
    desired = spec.get("config")
    if not isinstance(desired, dict) or "customFieldPosition" not in desired:
        return False
    config = current.get("config")
    if not isinstance(config, dict):
        config = {}
    return config.get("customFieldPosition") != desired["customFieldPosition"]


def _type_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return str(value)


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
            f"with {response.status_code}: {response.text}",
            status_code=response.status_code,
            body=response.text,
        ) from exc
