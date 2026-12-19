from types import SimpleNamespace

from app.os.supplier_auto_match import _detail_identity
from app.services.supplier_match_policy import evaluate


def test_provenance_alone_is_not_enough_without_supplier_facts():
    product = SimpleNamespace(
        name="테스트컵", fulfillment_mode="dropship",
        content_json='{"supplier_origin":{"supplier_code":"onchannel","supplier_product_id":"ABC"},"images":["https://img.test/a.jpg"]}',
    )
    supplier_product = SimpleNamespace(
        supplier_id="onchannel", raw_id="ABC", name="테스트컵",
        images=["https://img.test/a.jpg"], options=[],
        raw_data={"prd_code":"ABC"}, supply_price=2000,
    )
    master, candidate = _detail_identity(product, None, supplier_product)
    assert master["manufacturer_code"] == candidate["manufacturer_code"]
    assert evaluate(master, candidate).status == "REVIEW"


def test_changed_supplier_product_identity_is_not_exact():
    product = SimpleNamespace(name="테스트컵", fulfillment_mode="dropship",
        content_json='{"supplier_origin":{"supplier_code":"onchannel","supplier_product_id":"ABC"}}')
    candidate = SimpleNamespace(supplier_id="ownerclan", raw_id="ABC", name="테스트컵",
        images=[], options=[], raw_data={}, supply_price=2000)
    master, offer = _detail_identity(product, None, candidate)
    assert master["manufacturer_code"] != offer["manufacturer_code"] or not master["manufacturer_code"]
    assert evaluate(master, offer).status != "EXACT"
