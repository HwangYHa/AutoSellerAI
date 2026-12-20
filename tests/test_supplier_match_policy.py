from app.services.supplier_match_policy import evaluate, select_cheapest_verified


MASTER = {
    "name": "검정 머그컵", "manufacturer_code": "MD-01", "barcode": "8801234567890",
    "option_key": "black", "model": "M1", "pack_size": "1", "unit": "ea",
    "image_verified": True, "fulfillment_mode": "dropship",
}
OFFER = {
    **MASTER, "supplier_code": "onchannel", "supplier_product_id": "123",
    "supply_price_krw": 5000, "shipping_fee_krw": 2500,
    "moq": 1, "stock_known": True, "stock_qty": 7,
    "online_sale_allowed": True, "variant_identity_verified": True,
}


def test_exact_offer_is_eligible():
    decision = evaluate(MASTER, OFFER)
    assert (decision.status, decision.landed_cost_krw) == ("EXACT", 7500)


def test_rejects_multi_pack_and_moq_over_one():
    assert evaluate(MASTER, {**OFFER, "pack_size": "2"}).status == "REJECT"
    assert evaluate(MASTER, {**OFFER, "moq": 2}).status == "REJECT"


def test_never_accepts_name_similarity_without_identity():
    assert evaluate(MASTER, {**OFFER, "manufacturer_code": "", "barcode": ""}).status == "REVIEW"


def test_unknown_shipping_or_stock_is_not_zero():
    assert evaluate(MASTER, {**OFFER, "shipping_fee_krw": None}).status == "REVIEW"
    assert evaluate(MASTER, {**OFFER, "stock_known": False}).status == "REVIEW"


def test_selects_cheapest_total_landed_cost_not_supply_price():
    cheap = {**OFFER, "supplier_code": "domesin", "supply_price_krw": 5500, "shipping_fee_krw": 1000}
    expensive = {**OFFER, "supplier_code": "ownerclan", "supply_price_krw": 4000, "shipping_fee_krw": 4000}
    choice, decisions = select_cheapest_verified(MASTER, [expensive, cheap])
    assert choice["supplier_code"] == "domesin"
    assert all(x.status == "EXACT" for x in decisions)
