"""Integration tests for ingestion, MPN cross-matching, alert rules, and FastAPI routes."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.connectors.base import NormalizedItem
from app.db.session import Base, get_db
from app.main import create_app
from app.services.sync_service import ingest_items
from fastapi.testclient import TestClient


def _make_test_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    app = create_app()
    app.router.lifespan_context = None  # Skip production Postgres init & cron during unit test

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    return TestClient(app), TestingSession


def test_ingest_cross_matches_deltron_ingram_and_creates_alerts():
    client, TestingSession = _make_test_client()
    with TestingSession() as db:
        ingram_res = ingest_items(
            db,
            distributor_code="ingram",
            trigger_type="manual",
            endpoint="/resellers/v6/catalog",
            items=[
                NormalizedItem(
                    distributor_code="ingram",
                    dist_sku="6298456",
                    part_number="SNV3S/1000G",
                    ean_upc="740617344790",
                    brand_raw="Kingston",
                    title="Kingston NV3 1TB M.2 NVMe",
                    category_name="INTERNAL SOLID STATE DRIVE",
                    price_regular=155.0,
                    stock_lima=25,
                )
            ],
            allow_llm_classification=False,
        )
        assert ingram_res["items_fetched"] == 1

        deltron_res = ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="manual",
            endpoint="/api/catalogo",
            items=[
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="SSDKTSNV3M1000",
                    part_number="SNV3S/1000G",
                    brand_raw="KINGSTON",
                    title="SSD Kingston NV3 1TB M.2",
                    category_name="UNIDADES DE DISCO SOLIDO (SSD)",
                    price_regular=150.0,
                    price_promo=115.0,
                    promo_text="Super Promo NV3 1TB $115 + IGV",
                    stock_arequipa=6,
                    stock_lima=14,
                ),
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="SWKL1042D5EFSA",
                    part_number="KL1042D5EFSA",
                    brand_raw="KASPERSKY",
                    title="Kaspersky Plus 5PC 1Y",
                    category_name="SOFTWARE",
                    price_regular=34.0,
                    price_promo=20.98,
                    promo_text="PROMO 3+2 KASPERSKY PLUS 5PC 1Y",
                    stock_lima=20,
                ),
            ],
            allow_llm_classification=False,
        )
        assert deltron_res["items_fetched"] == 2
        assert deltron_res["alerts_created"] == 1  # Volume trap excluded by unit_deals_only rule

    deals_resp = client.get("/api/deals?min_score=40&hub=arequipa")
    assert deals_resp.status_code == 200
    payload = deals_resp.json()
    assert payload["total"] == 1
    deal = payload["items"][0]
    assert deal["dist_sku"] == "SSDKTSNV3M1000"
    assert deal["competitor"]["distributor"] == "ingram"
    assert deal["competitor"]["effective_price"] == 155.0
    assert deal["score_breakdown"]["arbitrage_pts"] > 0

    inbox_resp = client.get("/api/alerts/inbox")
    assert inbox_resp.status_code == 200
    assert inbox_resp.json()["unread_count"] == 1

    sync_resp = client.get("/api/sync/status")
    assert sync_resp.status_code == 200
    quota = sync_resp.json()["deltron"]["quota"]
    assert quota["used_24h"] == 1
    assert quota["used_4h"] == 1
    assert quota["remaining_24h"] == 7
    assert quota["remaining_4h"] == 3
    assert quota["next_4h_reset_at"] is not None
    assert quota["next_24h_reset_at"] is not None
    assert quota["next_scheduled_sync_at"] is not None
    assert quota["last_analysis_at"] is not None
    assert quota["scheduled_hours_lima"] == [8, 20]


def test_priority_only_filter_stock_traceability_and_catchup_schedule():
    from datetime import datetime, timezone
    from app.connectors.deltron import last_scheduled_lima_slot
    from app.db.models import SyncRun
    from app.services.sync_service import should_run_catchup_sync

    client, TestingSession = _make_test_client()
    with TestingSession() as db:
        ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="manual",
            endpoint="/api/catalogo",
            items=[
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="RAMKST16DDR5",
                    part_number="KF556C40BB-16",
                    brand_raw="KINGSTON",
                    title="Memoria RAM Fury Beast 16GB DDR5",
                    category_name="MEMORIAS RAM",
                    price_regular=95.0,
                    price_promo=68.0,
                    promo_text="Super Promo RAM DDR5",
                    stock_arequipa=5,
                    stock_lima=12,
                    stock_other=2,
                ),
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="SSDKST1TB",
                    part_number="SNV3S/1000G",
                    brand_raw="KINGSTON",
                    title="SSD NV3 1TB",
                    category_name="UNIDADES DE DISCO SOLIDO (SSD)",
                    price_regular=120.0,
                    price_promo=88.0,
                    promo_text="Promo SSD",
                    stock_arequipa=4,
                    stock_lima=10,
                ),
            ],
            allow_llm_classification=False,
        )
        # Second snapshot to verify multi-point stock_summary & price_summary deltas
        ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="scheduled",
            endpoint="/api/catalogo",
            items=[
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="RAMKST16DDR5",
                    part_number="KF556C40BB-16",
                    brand_raw="KINGSTON",
                    title="Memoria RAM Fury Beast 16GB DDR5",
                    category_name="MEMORIAS RAM",
                    price_regular=95.0,
                    price_promo=64.0,
                    promo_text="Super Promo RAM DDR5",
                    stock_arequipa=3,
                    stock_lima=10,
                    stock_other=1,
                ),
            ],
            allow_llm_classification=False,
        )

    hp_resp = client.get("/api/deals?min_score=0&priority_only=true")
    assert hp_resp.status_code == 200
    hp_data = hp_resp.json()
    assert hp_data["total"] == 1
    ram_deal = hp_data["items"][0]
    assert ram_deal["dist_sku"] == "RAMKST16DDR5"
    assert ram_deal["is_high_priority"] is True
    assert ram_deal["score_breakdown"]["category_pts"] == 10.0
    assert len(ram_deal["price_trend"]) == 2
    assert len(ram_deal["stock_trend"]) == 2
    assert ram_deal["stock_trend"] == [19, 14]

    stats_resp = client.get("/api/deals/stats")
    assert stats_resp.status_code == 200
    assert stats_resp.json()["high_priority_in_stock"] == 1

    detail_resp = client.get(f"/api/catalog/{ram_deal['id']}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["stock_summary"]["points_count"] == 2
    assert detail["stock_summary"]["current_total"] == 14
    assert detail["stock_summary"]["min_total"] == 14
    assert detail["stock_summary"]["max_total"] == 19
    assert detail["stock_summary"]["delta_total_vs_prev"] == -5
    assert detail["stock_summary"]["delta_aqp_vs_prev"] == -2
    assert detail["price_summary"]["min_effective"] == 64.0
    assert detail["history"][0]["stock_other"] == 2
    assert detail["history"][1]["stock_other"] == 1

    # Verify catch-up logic around 08:00 AM and 08:00 PM Lima (UTC-5)
    # 10:30 Lima = 15:30 UTC -> last slot is 08:00 Lima = 13:00 UTC
    now_1030_lima = datetime(2026, 11, 30, 15, 30, tzinfo=timezone.utc)
    slot = last_scheduled_lima_slot(now_1030_lima)
    assert slot == datetime(2026, 11, 30, 13, 0, tzinfo=timezone.utc)

    # Empty catch-up check on a fresh DB where last run was yesterday before 08:00 Lima slot
    _, Session2 = _make_test_client()
    with Session2() as db2:
        db2.add(
            SyncRun(
                distributor_code="deltron",
                trigger_type="cron",
                status="completed",
                endpoint="/api/catalogo",
                started_at=datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc),  # 20:00 Lima Nov 29
                finished_at=datetime(2026, 11, 30, 1, 1, tzinfo=timezone.utc),
            )
        )
        db2.commit()
        assert should_run_catchup_sync(db2, distributor_code="deltron", now_utc=now_1030_lima) is True

        db2.add(
            SyncRun(
                distributor_code="deltron",
                trigger_type="cron",
                status="completed",
                endpoint="/api/catalogo",
                started_at=datetime(2026, 11, 30, 13, 5, tzinfo=timezone.utc),  # 08:05 Lima Nov 30
                finished_at=datetime(2026, 11, 30, 13, 6, tzinfo=timezone.utc),
            )
        )
        db2.commit()
        assert should_run_catchup_sync(db2, distributor_code="deltron", now_utc=now_1030_lima) is False

    # Verify CronTrigger explicitly locks to America/Lima even inside UTC containers
    from app.main import DAILY_SYNC_CRON

    assert str(DAILY_SYNC_CRON.timezone) == "America/Lima"
    ref_utc = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)  # 15:00 Lima -> next is 20:00 Lima = 01:00Z Dec 2
    next_fire = DAILY_SYNC_CRON.get_next_fire_time(None, ref_utc)
    assert next_fire == datetime(2026, 12, 2, 1, 0, tzinfo=timezone.utc)


def test_multitoken_and_minicode_search_across_deals_and_catalog():
    client, TestingSession = _make_test_client()
    with TestingSession() as db:
        ingest_items(
            db,
            distributor_code="deltron",
            trigger_type="manual",
            endpoint="/api/catalogo",
            items=[
                NormalizedItem(
                    distributor_code="deltron",
                    dist_sku="NBASX1504VBQ569",
                    mini_code="515967",
                    part_number="90NB13Y1-M03FZ0",
                    brand_raw="ASUS - CONSUMO",
                    title="NB AS 15.6 C5-120U 16GB 512GB",
                    category_name="NOTEBOOKS LAPTOPS PORTATILES",
                    price_regular=590.0,
                    price_promo=None,
                    stock_arequipa=0,
                    stock_lima=10,
                ),
            ],
            allow_llm_classification=False,
        )

    # Default /api/deals (min_score=0, hub=all) returns regular in-stock products too
    all_deals = client.get("/api/deals").json()
    assert all_deals["total"] == 1

    # Multi-word non-contiguous query ("asus 16gb") must match brand + title across tokens
    r_deals = client.get("/api/deals", params={"q": "asus 16gb"}).json()
    assert r_deals["total"] == 1
    assert r_deals["items"][0]["dist_sku"] == "NBASX1504VBQ569"

    # mini_code search works in both /api/deals and /api/catalog
    r_mini = client.get("/api/catalog", params={"q": "515967"}).json()
    assert r_mini["total"] == 1
    assert r_mini["items"][0]["dist_sku"] == "NBASX1504VBQ569"


def test_price_change_signal_avoids_false_unchanged_and_tracks_drops_and_increases():
    from datetime import datetime, timedelta, timezone
    from app.api.routes_deals import _compute_price_change_signal

    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    # Dropped yesterday afternoon and stayed at lower price today -> still 'dropped' (green) within 72h
    sig_drop = _compute_price_change_signal(
        [
            (t0, 520.0),
            (t0 + timedelta(hours=11), 480.0),
            (t0 + timedelta(hours=20), 480.0),
        ]
    )
    assert sig_drop["status"] == "dropped"
    assert sig_drop["delta_usd"] == -40.0
    assert sig_drop["ref_price"] == 520.0

    # Price climbed above previous day -> 'increased' (red)
    sig_inc = _compute_price_change_signal(
        [
            (t0, 480.0),
            (t0 + timedelta(hours=20), 530.0),
        ]
    )
    assert sig_inc["status"] == "increased"
    assert sig_inc["delta_usd"] == 50.0

    # Constant price across captures or older than 72h -> 'unchanged' (orange)
    sig_flat = _compute_price_change_signal(
        [
            (t0, 500.0),
            (t0 + timedelta(hours=20), 500.0),
        ]
    )
    assert sig_flat["status"] == "unchanged"
    assert sig_flat["delta_usd"] == 0.0


