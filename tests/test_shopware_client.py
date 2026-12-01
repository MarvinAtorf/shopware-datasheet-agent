"""Shopware Admin API client tests against mocked HTTP."""

import json

import httpx
import pytest
import respx

from shopware.client import FieldSetSync, FieldTypeMismatch, ShopwareClient, ShopwareError

BASE = "http://shopware.test"


def _token_route(respx_mock: respx.MockRouter, token: str = "tok") -> respx.Route:
    return respx_mock.post(f"{BASE}/api/oauth/token").mock(
        return_value=httpx.Response(200, json={"access_token": token})
    )


def _field(name: str, schema_type: str, position: int) -> dict:
    return {
        "name": name,
        "type": schema_type,
        "config": {
            "label": {"en-GB": "Weight"},
            "customFieldPosition": position,
        },
    }


def _stored(field: dict, field_id: str = "cf-1") -> dict:
    return {"id": field_id, **field}


def _existing_set() -> None:
    respx.post(f"{BASE}/api/search/custom-field-set").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "set-1"}]})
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

    assert outcome == FieldSetSync("created")
    assert create.called


@respx.mock
def test_skips_custom_field_set_when_it_exists() -> None:
    _token_route(respx)
    weight = _field("custom_widget_weight_grams", "int", 1)
    _existing_set()
    respx.post(f"{BASE}/api/search/custom-field").mock(
        return_value=httpx.Response(200, json={"data": [_stored(weight)]})
    )
    create_set = respx.post(f"{BASE}/api/custom-field-set").mock(
        return_value=httpx.Response(204)
    )
    create_field = respx.post(f"{BASE}/api/custom-field").mock(
        return_value=httpx.Response(204)
    )
    patch_field = respx.patch(f"{BASE}/api/custom-field/cf-1").mock(
        return_value=httpx.Response(204)
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        outcome = client.ensure_custom_field_set(
            {"name": "custom_widget", "customFields": [weight]}
        )

    assert outcome == FieldSetSync("exists")
    assert not create_set.called
    assert not create_field.called
    assert not patch_field.called


@respx.mock
def test_adds_missing_fields_to_an_existing_set() -> None:
    _token_route(respx)
    weight = _field("custom_widget_weight_grams", "int", 1)
    length = _field("custom_widget_length_mm", "float", 2)
    _existing_set()
    search = respx.post(f"{BASE}/api/search/custom-field").mock(
        return_value=httpx.Response(200, json={"data": [_stored(weight)]})
    )
    create_field = respx.post(f"{BASE}/api/custom-field").mock(
        return_value=httpx.Response(204)
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        outcome = client.ensure_custom_field_set(
            {"name": "custom_widget", "customFields": [weight, length]}
        )

    assert outcome == FieldSetSync("updated")
    assert json.loads(search.calls.last.request.content)["filter"] == [
        {"type": "equals", "field": "customFieldSetId", "value": "set-1"}
    ]
    assert create_field.call_count == 1
    assert json.loads(create_field.calls.last.request.content) == {
        **length,
        "customFieldSetId": "set-1",
    }


@respx.mock
def test_updates_position_without_changing_an_existing_field() -> None:
    _token_route(respx)
    weight = _field("custom_widget_weight_grams", "int", 4)
    stored = _stored(_field("custom_widget_weight_grams", "int", 1))
    _existing_set()
    respx.post(f"{BASE}/api/search/custom-field").mock(
        return_value=httpx.Response(200, json={"data": [stored]})
    )
    patch_field = respx.patch(f"{BASE}/api/custom-field/cf-1").mock(
        return_value=httpx.Response(204)
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        outcome = client.ensure_custom_field_set(
            {"name": "custom_widget", "customFields": [weight]}
        )

    assert outcome == FieldSetSync("updated")
    assert json.loads(patch_field.calls.last.request.content) == {
        "config": {
            "label": {"en-GB": "Weight"},
            "customFieldPosition": 4,
        }
    }


@respx.mock
def test_reports_type_mismatch_without_changing_type() -> None:
    _token_route(respx)
    weight = _field("custom_widget_weight_grams", "int", 4)
    stored = _stored(_field("custom_widget_weight_grams", "text", 1))
    _existing_set()
    respx.post(f"{BASE}/api/search/custom-field").mock(
        return_value=httpx.Response(200, json={"data": [stored]})
    )
    create_field = respx.post(f"{BASE}/api/custom-field").mock(
        return_value=httpx.Response(204)
    )
    patch_field = respx.patch(f"{BASE}/api/custom-field/cf-1").mock(
        return_value=httpx.Response(204)
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        outcome = client.ensure_custom_field_set(
            {"name": "custom_widget", "customFields": [weight]}
        )

    body = json.loads(patch_field.calls.last.request.content)
    assert "type" not in body
    assert body["config"]["customFieldPosition"] == 4
    assert body["config"]["label"] == {"en-GB": "Weight"}
    assert not create_field.called
    assert outcome == FieldSetSync(
        "updated",
        (
            FieldTypeMismatch(
                name="custom_widget_weight_grams",
                shopware_type="text",
                schema_type="int",
            ),
        ),
    )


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


@respx.mock
def test_searches_products_by_number_or_name() -> None:
    _token_route(respx)
    search = respx.post(f"{BASE}/api/search/product").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "p1", "productNumber": "SW1", "name": "Press"}]},
        )
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        products = client.search_products("Press")

    assert products[0]["name"] == "Press"
    body = json.loads(search.calls.last.request.content)
    assert body["filter"] == [
        {
            "type": "multi",
            "operator": "or",
            "queries": [
                {"type": "contains", "field": "productNumber", "value": "Press"},
                {"type": "contains", "field": "name", "value": "Press"},
            ],
        }
    ]
    assert body["includes"]["product"] == [
        "id",
        "productNumber",
        "name",
        "description",
        "customFields",
    ]


@respx.mock
def test_reads_product_by_id() -> None:
    _token_route(respx)
    search = respx.post(f"{BASE}/api/search/product").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "p1",
                        "productNumber": "SW1",
                        "name": "Press",
                        "description": "Old",
                        "customFields": {"custom_widget_ready": False},
                    }
                ]
            },
        )
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        product = client.read_product("p1")

    assert product["description"] == "Old"
    assert product["customFields"]["custom_widget_ready"] is False
    body = json.loads(search.calls.last.request.content)
    assert body["ids"] == ["p1"]


@respx.mock
def test_unknown_product_id_raises() -> None:
    _token_route(respx)
    respx.post(f"{BASE}/api/search/product").mock(
        return_value=httpx.Response(200, json={"data": []})
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        with pytest.raises(ShopwareError, match="p-missing"):
            client.read_product("p-missing")


@respx.mock
def test_patch_product_returns_status_and_body() -> None:
    _token_route(respx)
    patch = respx.patch(f"{BASE}/api/product/p1").mock(return_value=httpx.Response(204))
    payload = {"description": "Hello", "customFields": {"custom_widget_ready": False}}

    with ShopwareClient(BASE, "id", "secret") as client:
        response = client.patch_product("p1", payload)

    assert response.status_code == 204
    assert response.body == ""
    assert json.loads(patch.calls.last.request.content) == payload


@respx.mock
def test_patch_product_error_keeps_status_and_body() -> None:
    _token_route(respx)
    respx.patch(f"{BASE}/api/product/p1").mock(
        return_value=httpx.Response(400, text='{"errors":[{"detail":"nope"}]}')
    )

    with ShopwareClient(BASE, "id", "secret") as client:
        with pytest.raises(ShopwareError) as caught:
            client.patch_product("p1", {"customFields": {"custom_widget_ready": False}})

    assert caught.value.status_code == 400
    assert caught.value.body is not None
    assert "nope" in caught.value.body
