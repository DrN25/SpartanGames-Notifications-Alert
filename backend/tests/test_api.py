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
