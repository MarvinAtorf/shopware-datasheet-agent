"""Shopware Admin API client tests against mocked HTTP."""

import json

import httpx
import pytest
import respx

from shopware.client import ShopwareClient, ShopwareError

BASE = "http://shopware.test"


def _token_route(respx_mock: respx.MockRouter, token: str = "tok") -> respx.Route:
    return respx_mock.post(f"{BASE}/api/oauth/token").mock(
        return_value=httpx.Response(200, json={"access_token": token})
    )


@respx.mock
def test_lists_products() -> None:
    _token_route(respx)
    respx.post(f"{BASE}/api/search/product").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "p1",
                        "productNumber": "SW10000",
                        "name": "Demo product",
                        "customFields": {},
                    }
                ]
            },
        )
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        products = client.list_products()

    assert products == [
        {
            "id": "p1",
            "productNumber": "SW10000",
            "name": "Demo product",
            "customFields": {},
        }
    ]


@respx.mock
def test_reads_product_from_json_api_attributes() -> None:
    _token_route(respx)
    respx.post(f"{BASE}/api/search/product").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "p1",
                        "type": "product",
                        "attributes": {
                            "productNumber": "SW10000",
                            "name": "Demo product",
                            "customFields": {"custom_widget_weight_grams": 1},
                        },
                    }
                ]
            },
        )
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        product = client.read_product_by_number("SW10000")

    assert product["id"] == "p1"
    assert product["productNumber"] == "SW10000"
    assert product["customFields"]["custom_widget_weight_grams"] == 1


@respx.mock
def test_unknown_product_number_raises() -> None:
    _token_route(respx)
    respx.post(f"{BASE}/api/search/product").mock(
        return_value=httpx.Response(200, json={"data": []})
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        with pytest.raises(ShopwareError, match="SW-MISSING"):
            client.read_product_by_number("SW-MISSING")


@respx.mock
def test_creates_custom_field_set_when_missing() -> None:
    _token_route(respx)
    respx.post(f"{BASE}/api/search/custom-field-set").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    create = respx.post(f"{BASE}/api/custom-field-set").mock(
        return_value=httpx.Response(204)
    )
    field_set = {"name": "custom_widget", "customFields": []}

    with ShopwareClient(BASE, "id", "secret") as client:
        outcome = client.ensure_custom_field_set(field_set)

    assert outcome == "created"
    assert create.called


@respx.mock
def test_skips_custom_field_set_when_it_exists() -> None:
    _token_route(respx)
    respx.post(f"{BASE}/api/search/custom-field-set").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "set-1"}]})
    )
    create = respx.post(f"{BASE}/api/custom-field-set").mock(
        return_value=httpx.Response(204)
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        outcome = client.ensure_custom_field_set({"name": "custom_widget"})

    assert outcome == "exists"
    assert not create.called


@respx.mock
def test_patches_only_custom_fields() -> None:
    _token_route(respx)
    patch = respx.patch(f"{BASE}/api/product/p1").mock(
        return_value=httpx.Response(204)
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        client.patch_custom_fields("p1", {"custom_widget_weight_grams": 1})

    assert patch.called
    assert json.loads(patch.calls.last.request.content) == {
        "customFields": {"custom_widget_weight_grams": 1}
    }


@respx.mock
def test_reauthenticates_after_401() -> None:
    tokens = respx.post(f"{BASE}/api/oauth/token").mock(
        side_effect=[
            httpx.Response(200, json={"access_token": "old"}),
            httpx.Response(200, json={"access_token": "new"}),
        ]
    )
    search = respx.post(f"{BASE}/api/search/product").mock(
        side_effect=[
            httpx.Response(401, text="expired"),
            httpx.Response(200, json={"data": [{"id": "p1", "productNumber": "SW1"}]}),
        ]
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        products = client.list_products()

    assert products[0]["productNumber"] == "SW1"
    assert tokens.call_count == 2
    assert search.call_count == 2
    assert search.calls.last.request.headers["Authorization"] == "Bearer new"
