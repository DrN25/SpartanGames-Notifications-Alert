"""Tests for implicit user interaction tracking, exponential time decay, and preference scoring."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.connectors.base import NormalizedItem
from app.db.session import Base, get_db
from app.intelligence.preferences import (
    get_user_profile_summary,
    load_preference_model,
    record_user_interaction,
    score_listing_for_user,
)
from app.main import create_app
from app.services.chat_tools import execute_tool_call
from app.services.sync_service import ingest_items


def _make_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    app = create_app()
    app.router.lifespan_context = None

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    return TestClient(app), TestingSession


def test_preference_engine_learns_from_clicks_dwell_and_time_decay():
    client, TestingSession = _make_client()
    with TestingSession() as db:
        ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="manual",
            endpoint="/api/catalogo",
            items=[
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="RAMKST16D5",
                    part_number="KF556C40BB-16",
                    brand_raw="KINGSTON",
                    title="MEMORIA RAM 16GB DDR5 5600MHZ KINGSTON FURY",
                    category_name="MEMORIAS RAM",
                    subcategory_name="MEM SODIMM DDR5",
                    price_regular=95.0,
                    price_promo=68.0,
                    promo_text="Super Promo RAM DDR5",
                    stock_arequipa=6,
                    stock_lima=10,
                ),
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="RAMKST32D5",
                    part_number="KF556C40BB-32",
                    brand_raw="KINGSTON",
                    title="MEMORIA RAM 32GB DDR5 5600MHZ KINGSTON FURY",
                    category_name="MEMORIAS RAM",
                    subcategory_name="MEM SODIMM DDR5",
                    price_regular=170.0,
                    price_promo=130.0,
                    promo_text="Promo RAM 32GB DDR5",
                    stock_arequipa=4,
                    stock_lima=8,
                ),
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="MONLGOFFICE",
                    part_number="24MR400-B",
                    brand_raw="LG",
                    title="MONITOR LG 24 IPS FULL HD",
                    category_name="MONITORES",
                    subcategory_name="MON 24 PULGADAS",
                    price_regular=140.0,
                    price_promo=98.0,
                    promo_text="Descuento unidad monitor LG",
                    stock_arequipa=5,
                    stock_lima=12,
                ),
            ],
            allow_llm_classification=False,
        )

    # Cold start: confidence is 0 and recommended deals stay ordered by objective deal_score
    prof0 = client.get("/api/preferences/profile").json()
    assert prof0["confidence_pct"] == 0
    deals0 = client.get("/api/deals?min_score=0&sort_by=recommended").json()
    assert deals0["profile_confidence_pct"] == 0

    ram1 = next(d for d in deals0["items"] if d["dist_sku"] == "RAMKST16D5")
    ram2 = next(d for d in deals0["items"] if d["dist_sku"] == "RAMKST32D5")
    mon = next(d for d in deals0["items"] if d["dist_sku"] == "MONLGOFFICE")

    # Simulate realistic user clicks, dwell time & live verification on RAM #1 + Monitor 35 days ago
    with TestingSession() as db:
        old_time = datetime.now(timezone.utc) - timedelta(days=35)
        record_user_interaction(
            db,
            event_type="view_detail",
            listing_id=mon["id"],
            surface="modal",
            now_utc=old_time,
        )
        # Verify old 35-day interaction decays significantly compared to fresh RAM interest
        now_utc = datetime.now(timezone.utc)
        record_user_interaction(db, event_type="view_detail", listing_id=ram1["id"], surface="modal", now_utc=now_utc)
        record_user_interaction(db, event_type="dwell_detail", listing_id=ram1["id"], dwell_seconds=60.0, surface="modal", now_utc=now_utc)
        record_user_interaction(db, event_type="live_verify", listing_id=ram1["id"], surface="modal", now_utc=now_utc)
        record_user_interaction(db, event_type="external_click", listing_id=ram1["id"], surface="modal", now_utc=now_utc)

        # Unseen sibling SKU (ram2) should inherit high affinity via category/brand/DDR5/hub match
        model = load_preference_model(db, now_utc=now_utc)
        assert model.confidence > 0.45

        from app.db.models import DistributorListing

        ram2_row = db.get(DistributorListing, ram2["id"])
        mon_row = db.get(DistributorListing, mon["id"])
        assert ram2_row is not None and mon_row is not None

        score_ram2 = score_listing_for_user(ram2_row, model)
        score_mon = score_listing_for_user(mon_row, model)
        assert score_ram2["preference_score"] > score_mon["preference_score"] + 25
        assert any("MEMORIAS RAM" in r for r in score_ram2["reasons"])

        tool_prof, _, _ = execute_tool_call(db, "get_user_preference_profile", {})
        assert tool_prof["top_categories"][0]["name"] == "MEMORIAS RAM"
        assert tool_prof["top_brands"][0]["name"] == "KINGSTON"

    # Also test HTTP tracking + personalized sorting via FastAPI
    trk = client.post(
        "/api/preferences/track",
        json={
            "event_type": "search_filter",
            "surface": "opportunities",
            "metadata": {"priority_only": True, "hub": "arequipa", "query": "DDR5 Kingston"},
        },
    )
    assert trk.status_code == 200
    assert trk.json()["confidence_pct"] >= 50

    deals_pref = client.get("/api/deals?min_score=0&sort_by=preference").json()
    assert deals_pref["profile_confidence_pct"] >= 50
    top_skus = [d["dist_sku"] for d in deals_pref["items"][:2]]
    assert "RAMKST16D5" in top_skus and "RAMKST32D5" in top_skus

    detail_res = client.get(f"/api/catalog/{ram2['id']}").json()
    assert detail_res["item"]["preference_score"] > 40

    reset_res = client.delete("/api/preferences/profile")
    assert reset_res.status_code == 200
    assert client.get("/api/preferences/profile").json()["confidence_pct"] == 0


def test_selective_deletion_of_searches_events_features_and_products():
    client, TestingSession = _make_client()
    with TestingSession() as db:
        ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="manual",
            endpoint="/api/catalogo",
            items=[
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="GPU4060ASUS",
                    part_number="DUAL-RTX4060-8G",
                    brand_raw="ASUS",
                    title="TARJETA DE VIDEO ASUS RTX 4060 8GB GDDR6",
                    category_name="TARJETAS DE VIDEO / DISPOSITIVOS DE VIDEO",
                    subcategory_name="TARJETAS DE VIDEO",
                    price_regular=420.0,
                    price_promo=355.0,
                    promo_text="Oferta GPU ASUS",
                    stock_arequipa=3,
                    stock_lima=5,
                ),
            ],
            allow_llm_classification=False,
        )

    gpu = client.get("/api/deals?min_score=0").json()["items"][0]

    # Track two distinct searches + one product view
    r1 = client.post(
        "/api/preferences/track",
        json={
            "event_type": "search_filter",
            "surface": "opportunities",
            "metadata": {"query": "RTX 4060 ASUS", "hub": "arequipa"},
        },
    )
    r2 = client.post(
        "/api/preferences/track",
        json={
            "event_type": "search_filter",
            "surface": "opportunities",
            "metadata": {"query": "DDR5 Kingston", "hub": "all"},
        },
    )
    r3 = client.post(
        "/api/preferences/track",
        json={"event_type": "view_detail", "listing_id": gpu["id"], "surface": "modal"},
    )
    assert r1.status_code == 200 and r2.status_code == 200 and r3.status_code == 200

    prof = client.get("/api/preferences/profile").json()
    queries = [s["query"] for s in prof["recent_searches"]]
    assert "RTX 4060 ASUS" in queries and "DDR5 Kingston" in queries

    # Delete a single searched phrase ("DDR5 Kingston")
    del_one = client.delete("/api/preferences/searches", params={"query": "DDR5 Kingston"})
    assert del_one.status_code == 200 and del_one.json()["deleted"] == 1
    prof_after = client.get("/api/preferences/profile").json()
    assert [s["query"] for s in prof_after["recent_searches"]] == ["RTX 4060 ASUS"]
    assert all(k["name"] != "DDR5" for k in prof_after["top_keywords"])

    # Delete a specific learned brand feature tag
    del_feat = client.delete(
        "/api/preferences/features",
        params={"feature_type": "brand", "feature_value": "ASUS"},
    )
    assert del_feat.status_code == 200 and del_feat.json()["deleted"] == 1
    assert all(b["name"] != "ASUS" for b in client.get("/api/preferences/profile").json()["top_brands"])

    # Delete remaining search history in bulk & single product affinity
    del_searches = client.delete("/api/preferences/searches")
    assert del_searches.status_code == 200 and del_searches.json()["deleted"] == 1
    del_prod = client.delete(f"/api/preferences/products/{gpu['id']}")
    assert del_prod.status_code == 200 and del_prod.json()["deleted"] == 1

    final_prof = client.get("/api/preferences/profile").json()
    assert final_prof["total_events"] == 0 and final_prof["confidence_pct"] == 0
