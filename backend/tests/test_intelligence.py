"""Unit tests for category tiers, MPN normalization, promo classification, and 0-100 Deal Score."""

from app.intelligence.categories import classify_category_tier, normalize_brand, normalize_mpn
from app.intelligence.promo_classifier import classify_promo_rules
from app.intelligence.scorer import HistoricalStats, compute_deal_score, compute_effective_price


def test_brand_and_mpn_normalization_matches_deltron_and_ingram():
    assert normalize_brand("LENOVO - IDEA") == "LENOVO"
    assert normalize_brand("LENOVO - THINKPAD") == "LENOVO"
    assert normalize_brand("HP COMERCIAL") == "HP"
    assert normalize_brand("HP ENTERPRISE - SERVIDORE") == "HPE"

    assert normalize_mpn("SA400S37/960G") == "SA400S37960G"
    assert normalize_mpn("SNV3S/1000G") == "SNV3S1000G"
    # Regional suffix '#ABM' vs '#ABA' must stay distinct
    assert normalize_mpn("D2TT9LA#ABM") == "D2TT9LA#ABM"
    assert normalize_mpn("D2TT9LA#ABM") != normalize_mpn("D2TT9LA#ABA")


def test_category_tier_covers_all_62_types():
    assert classify_category_tier("NOTEBOOKS LAPTOPS PORTATILES") == "core"
    assert classify_category_tier("UNIDADES DE DISCO SOLIDO (SSD)") == "core"
    assert classify_category_tier("UPS / ESTABILIZADORES / ACCESORIOS DE UPS") == "extended"
    assert classify_category_tier("SOFTWARE") == "software"
    assert classify_category_tier("REPUESTOS MONITORES") == "accessories_other"


def test_promo_classifier_real_deltron_cases():
    # Real unit promo: HP 250 G9
    v_unit = classify_promo_rules("PROMO!! NB HP 250RG9 C5120U/8/512/W11P DESDE $567.8+", 832.0, 567.8)
    assert v_unit is not None and v_unit.promo_type == "UNIT_DISCOUNT" and v_unit.min_qty == 1

    # Real unit promo + gift: HP AIO
    v_gift = classify_promo_rules("GRATIS (MOUSE TEROS) SUPER PROMO HP AIO OMNISTUDIO", 743.0, 658.5)
    assert v_gift is not None and v_gift.promo_type == "GIFT_INCLUDED"
    assert v_gift.gift_description and "MOUSE TEROS" in v_gift.gift_description

    # Real volume trap: Kaspersky 3+2
    v_vol = classify_promo_rules("PROMO 3+2 KASPERSKY PLUS 5PC 1Y", 34.0, 20.98)
    assert v_vol is not None and v_vol.promo_type == "VOLUME_TIER" and v_vol.min_qty == 3

    # Real volume trap: Epson 20 printers
    v_20 = classify_promo_rules("Compra 20 Impresoras Epson TM-T20IVL a $90+igv", 118.5, 82.0)
    assert v_20 is not None and v_20.promo_type == "VOLUME_TIER" and v_20.min_qty == 20

    # Real price_promo >= regular price with gift
    v_higher = classify_promo_rules("GRATIS (AUDIFONO TEROS) SUPER DELTRON DAYS $719", 717.0, 719.0)
    assert v_higher is not None and v_higher.promo_type == "PRICE_HIGHER_GIFT"

    # Real combo promo
    v_combo = classify_promo_rules("Combo: (1)ASUS RTX3060 12GB + (1)MB AS H610M-K D5", 320.0, 290.0)
    assert v_combo is not None and v_combo.promo_type == "BUNDLE_COMBO" and v_combo.combo_required


def test_deal_score_ranks_arequipa_unit_deal_above_volume_and_out_of_stock():
    unit_eff = compute_effective_price(832.0, 567.8, "UNIT_DISCOUNT")
    assert unit_eff == 567.8

    score_aqp, bd_aqp = compute_deal_score(
        price_regular=832.0,
        price_promo=567.8,
        effective_price=unit_eff,
        promo_type="UNIT_DISCOUNT",
        promo_min_qty=1,
        stock_arequipa=4,
        stock_lima=10,
        stock_other=0,
        category_tier="core",
        history=HistoricalStats(median_30d=832.0, min_90d=790.0, sample_count=10),
        competitor_price=790.0,
    )
    score_lima, _ = compute_deal_score(
        price_regular=832.0,
        price_promo=567.8,
        effective_price=unit_eff,
        promo_type="UNIT_DISCOUNT",
        promo_min_qty=1,
        stock_arequipa=0,
        stock_lima=10,
        stock_other=0,
        category_tier="core",
        history=HistoricalStats(median_30d=832.0, min_90d=790.0, sample_count=10),
        competitor_price=790.0,
    )
    score_vol, _ = compute_deal_score(
        price_regular=118.5,
        price_promo=82.0,
        effective_price=compute_effective_price(118.5, 82.0, "VOLUME_TIER"),
        promo_type="VOLUME_TIER",
        promo_min_qty=20,
        stock_arequipa=9,
        stock_lima=31,
        stock_other=10,
        category_tier="extended",
        history=HistoricalStats(),
    )
    score_oos, _ = compute_deal_score(
        price_regular=832.0,
        price_promo=567.8,
        effective_price=unit_eff,
        promo_type="UNIT_DISCOUNT",
        promo_min_qty=1,
        stock_arequipa=0,
        stock_lima=0,
        stock_other=0,
        category_tier="core",
        history=HistoricalStats(),
    )

    assert score_aqp > score_lima
    assert bd_aqp["logistics_hub"] == "Arequipa"
    assert score_aqp >= 85
    assert score_vol < 40
    assert score_oos <= 20


def test_deltron_live_sku_response_unwraps_items_array(monkeypatch):
    from app.connectors.deltron import DeltronClient

    class FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload

        def json(self):
            return self._payload

    class FakeHttpxClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url, **_kwargs):
            if url.endswith("/api/precio"):
                return FakeResp({
                    "status": "ok",
                    "result": {"total": 1, "items": [{"sku": "NBLEN82YU00X6LM", "price": 621.0, "price_promo": 430.5}]},
                })
            return FakeResp({
                "status": "ok",
                "result": {
                    "items": [{
                        "sku": "NBLEN82YU00X6LM",
                        "stock": {"almacenes": [{"almacen_id": "020", "almacen_name": "AREQUIPA", "cantidad": 20, "hay_mas": True}]},
                    }]
                },
            })

    monkeypatch.setattr(DeltronClient, "get_token", lambda self, db: "tok")
    monkeypatch.setattr("app.connectors.deltron.httpx.Client", FakeHttpxClient)
    live = DeltronClient().fetch_live_sku(None, "NBLEN82YU00X6LM")
    assert live["price_regular"] == 621.0
    assert live["price_promo"] == 430.5
    assert live["stock_arequipa"] == 20


def test_high_priority_ram_and_gpu_receive_10_category_points():
    from app.intelligence.categories import classify_category_tier, is_high_priority_hardware

    assert classify_category_tier("MEMORIAS RAM") == "core"
    assert classify_category_tier("TARJETAS DE VIDEO / DISPOSITIVOS DE VIDEO") == "core"
    assert is_high_priority_hardware("MEMORIAS RAM", "MEMORIA DDR5 16GB KINGSTON") is True
    assert is_high_priority_hardware("TARJETAS DE VIDEO / DISPOSITIVOS DE VIDEO", "VIDEO RTX 4060 8GB") is True
    assert is_high_priority_hardware("NOTEBOOKS LAPTOPS PORTATILES", "NOTEBOOK RTX 4060 16GB RAM") is False

    base_kwargs = dict(
        price_regular=300.0,
        price_promo=210.0,
        effective_price=210.0,
        promo_type="UNIT_DISCOUNT",
        promo_min_qty=1,
        stock_arequipa=4,
        stock_lima=10,
        stock_other=0,
        category_tier="core",
        history=HistoricalStats(),
    )
    score_hp, bd_hp = compute_deal_score(**base_kwargs, is_high_priority=True)
    score_core, bd_core = compute_deal_score(**base_kwargs, is_high_priority=False)

    assert bd_hp["category_pts"] == 10.0
    assert bd_hp["high_priority"] is True
    assert bd_core["category_pts"] == 5.0
    assert bd_core["high_priority"] is False
    assert score_hp == score_core + 5.0
