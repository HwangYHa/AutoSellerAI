from __future__ import annotations

from types import SimpleNamespace

from app.os.supplier_evidence import candidate_evidence, catalog_item_from_candidate
from app.suppliers.adapter_ownerclan import OwnerClanAdapter
from app.suppliers.ownerclan import OwnerClanClient


def test_ownerclan_token_extraction_supports_common_shapes():
    assert OwnerClanClient._extract_token("abc") == "abc"
    assert OwnerClanClient._extract_token({"token": "t1"}) == "t1"
    assert OwnerClanClient._extract_token({"access_token": "t2"}) == "t2"
    assert OwnerClanClient._extract_token({"data": {"jwt": "t3"}}) == "t3"
    assert OwnerClanClient._extract_token({}) == ""


def test_ownerclan_adapter_normalizes_options_price_and_stock():
    raw = {
        "key": "W000000",
        "name": "오너클랜 테스트 상품",
        "model": "MODEL-1",
        "production": "테스트 제조사",
        "origin": "KR",
        "shippingFee": 2500,
        "openmarketSellable": True,
        "category": {"key": "C1", "name": "생활", "fullName": "생활 > 테스트"},
        "images": ["https://example.test/a.jpg"],
        "options": [
            {
                "key": "OPT-RED-95",
                "price": 35000,
                "quantity": 23,
                "optionAttributes": [
                    {"name": "색상", "value": "RED"},
                    {"name": "사이즈", "value": "95"},
                ],
            },
            {
                "key": "OPT-BLUE-100",
                "price": 37000,
                "quantity": 7,
                "optionAttributes": [
                    {"name": "색상", "value": "BLUE"},
                    {"name": "사이즈", "value": "100"},
                ],
            },
        ],
    }

    product = OwnerClanAdapter()._normalize(raw)

    assert product.supplier_id == "ownerclan"
    assert product.raw_id == "W000000"
    assert product.name == "오너클랜 테스트 상품"
    assert product.supply_price == 35000
    assert product.stock == 30
    assert product.shipping_fee == 2500
    assert product.origin == "KR"
    assert product.category == "생활 > 테스트"
    assert product.images == ["https://example.test/a.jpg"]
    assert {x["name"] for x in product.options} == {"색상", "사이즈"}
    color = next(x for x in product.options if x["name"] == "색상")
    assert color["values"] == ["RED", "BLUE"]


def test_ownerclan_client_uses_sandbox_urls(monkeypatch):
    fake = SimpleNamespace(
        ownerclan_username="seller",
        ownerclan_password="pw",
        ownerclan_environment="sandbox",
    )
    monkeypatch.setattr("app.suppliers.ownerclan.get_settings", lambda: fake)
    client = OwnerClanClient()
    assert client.auth_url == "https://auth-sandbox.ownerclan.com/auth"
    assert client.graphql_url == "https://api-sandbox.ownerclan.com/v1/graphql"
    assert client.is_available() is True



def test_ownerclan_official_fields_become_canonical_evidence_without_guessing_moq():
    raw = {
        "key": "W123456",
        "name": "공식 필드 테스트",
        "price": 12000,
        "shippingFee": 0,
        "openmarketSellable": True,
        "boxQuantity": 24,
        "options": [
            {
                "key": "OPT-A",
                "price": 12000,
                "quantity": 4,
                "optionAttributes": [{"name": "색상", "value": "A"}],
            },
            {
                "key": "OPT-B",
                "price": 13000,
                "quantity": 6,
                "optionAttributes": [{"name": "색상", "value": "B"}],
            },
        ],
    }
    product = OwnerClanAdapter()._normalize(raw)
    evidence = candidate_evidence(product)

    assert evidence["shipping_fee_known"] is True
    assert evidence["shipping_fee_krw"] == 0
    assert evidence["stock_known"] is True
    assert evidence["stock_qty"] == 10
    assert evidence["variant_identity_verified"] is True
    assert evidence["online_sale_allowed_known"] is True
    assert evidence["online_sale_allowed"] is True
    # boxQuantity is not silently interpreted as minimum order quantity.
    assert evidence["moq_known"] is False
    assert evidence["moq"] is None

    item = catalog_item_from_candidate(product)
    assert item.online_sale_allowed is True
    assert len(item.variants) == 2
    assert {row.supplier_variant_id for row in item.variants} == {"OPT-A", "OPT-B"}
    assert {row.stock_qty for row in item.variants} == {4, 6}


def test_ownerclan_batch_lookup_uses_documented_items_by_keys_shape(monkeypatch):
    fake = SimpleNamespace(
        ownerclan_username="seller",
        ownerclan_password="pw",
        ownerclan_environment="sandbox",
    )
    monkeypatch.setattr("app.suppliers.ownerclan.get_settings", lambda: fake)
    client = OwnerClanClient()
    captured = {}

    def fake_graphql(query, variables=None, retry_auth=True):
        captured["query"] = query
        captured["variables"] = variables
        return {
            "itemsByKeys": [
                {"key": "W000001", "name": "A", "price": 1000, "options": []},
                {"key": "W000002", "name": "B", "price": 2000, "options": []},
            ]
        }

    monkeypatch.setattr(client, "graphql", fake_graphql)
    rows = client.get_items_by_keys(["W000001", "W000002", "W000001"])

    assert [row["key"] for row in rows] == ["W000001", "W000002"]
    assert "itemsByKeys(keys:" in captured["query"]
    assert '"W000001"' in captured["query"]
    assert "options" in captured["query"]
    assert "key" in captured["query"]
    assert captured["variables"] is None
