"""Tests for SSRF-guarded image pipeline and OpenRouter tool-calling chat endpoints."""

import io
import json
from PIL import Image, ImageDraw
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.connectors.base import NormalizedItem
from app.db.session import Base, get_db
from app.main import create_app
from app.services.image_pipeline import (
    ImagePipelineError,
    is_placeholder_image_url,
    sanitize_and_convert_webp,
    validate_public_http_url,
)
from app.services.sync_service import ingest_items


def _make_test_client():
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


def test_ssrf_blocks_loopback_private_and_bad_schemes():
    for blocked in (
        "http://127.0.0.1/test.png",
        "http://169.254.169.254/latest/meta-data",
        "http://192.168.1.10/img.jpg",
        "http://10.0.0.5/img.jpg",
        "file:///C:/Windows/win.ini",
        "ftp://example.com/a.jpg",
    ):
        with pytest.raises(ImagePipelineError):
            validate_public_http_url(blocked)


def test_placeholder_detection_and_pillow_webp_sanitization():
    assert is_placeholder_image_url("https://imagenes.deltron.com.pe/images/productos/items/blanco.jpg")
    assert is_placeholder_image_url("")
    assert is_placeholder_image_url("data:image/png;base64,AAA")
    assert not is_placeholder_image_url("https://imagenes.deltron.com.pe/images/productos/listados/BBADVMP6770/BBADVMP6770_1_1790631796.webp")

    # Pure solid white image (like blanco.jpg) must be rejected
    white_img = Image.new("RGB", (200, 200), (255, 255, 255))
    white_buf = io.BytesIO()
    white_img.save(white_buf, format="PNG")
    with pytest.raises(ImagePipelineError):
        sanitize_and_convert_webp(white_buf.getvalue())

    # Valid textured/hardware PNG converts and scales cleanly to <= 640px WebP
    real_img = Image.new("RGB", (900, 900), (245, 245, 245))
    draw = ImageDraw.Draw(real_img)
    draw.rectangle([150, 200, 750, 700], fill=(30, 40, 50))
    draw.ellipse([300, 320, 600, 580], fill=(16, 150, 100))
    real_buf = io.BytesIO()
    real_img.save(real_buf, format="PNG")

    webp_bytes, w, h = sanitize_and_convert_webp(real_buf.getvalue())
    assert len(webp_bytes) > 100
    assert w <= 640 and h <= 640


def test_image_file_route_blocks_traversal():
    client, _ = _make_test_client()
    r1 = client.get("/api/images/file/../../.env")
    assert r1.status_code in (400, 404)
    r2 = client.get("/api/images/file/secret.txt")
    assert r2.status_code == 400
    r3 = client.get("/api/images/file/listing_999999.webp")
    assert r3.status_code == 404


def test_lazy_web_search_skipped_when_distributor_url_succeeds(monkeypatch):
    from app.db.models import Distributor, DistributorListing
    from app.services.image_pipeline import recover_listing_image

    # Build a synthetic valid PNG byte buffer
    img = Image.new("RGB", (300, 300), (240, 240, 240))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 260, 260], fill=(12, 110, 79))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    # Extreme aspect-ratio banner must be rejected
    banner = Image.new("RGB", (900, 120), (10, 20, 30))
    b_buf = io.BytesIO()
    banner.save(b_buf, format="PNG")
    with pytest.raises(ImagePipelineError):
        sanitize_and_convert_webp(b_buf.getvalue())

    _, TestingSession = _make_test_client()
    with TestingSession() as db:
        dist = Distributor(code="deltron", name="Deltron")
        db.add(dist)
        db.commit()
        db.refresh(dist)

        listing = DistributorListing(
            distributor_id=dist.id,
            dist_sku="RAMTEST16G",
            part_number="KF556C40BB-16",
            brand_raw="KINGSTON",
            title="MEMORIA RAM 16GB DDR5",
            category_name="MEMORIAS RAM",
            image_url="https://imagenes.deltron.com.pe/images/productos/listados/RAMTEST16G.jpg",
            latest_stock_total=5,
            latest_deal_score=50,
        )
        db.add(listing)
        db.commit()
        db.refresh(listing)

        ddg_called = {"n": 0}
        monkeypatch.setattr(
            "app.services.image_pipeline.search_web_image_urls",
            lambda *_args, **_kwargs: ddg_called.__setitem__("n", ddg_called["n"] + 1) or [],
        )
        monkeypatch.setattr(
            "app.services.image_pipeline._download_bytes_safely",
            lambda *_args, **_kwargs: png_bytes,
        )

        res = recover_listing_image(db, listing, allow_web_search=True)
        assert res.status == "cached"
        assert res.source_type == "deltron"
        assert ddg_called["n"] == 0


def test_chat_endpoint_fallback_and_openrouter_tool_loop(monkeypatch):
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
                    dist_sku="NBLEN82YU00X6LM",
                    part_number="82YU00X6LM",
                    brand_raw="LENOVO",
                    title="NB LEN V15 R5-7520U/8/256/FREE",
                    category_name="NOTEBOOKS LAPTOPS PORTATILES",
                    price_regular=621.0,
                    price_promo=430.5,
                    promo_text="PRECIO ESPECIAL NB LEN V15",
                    image_url="https://imagenes.deltron.com.pe/images/productos/items/blanco.jpg",
                    stock_arequipa=20,
                    stock_lima=40,
                )
            ],
            allow_llm_classification=False,
        )

    # 1. Deals endpoint strips Deltron's blanco.jpg fake placeholder
    deals = client.get("/api/deals?min_score=0").json()["items"]
    assert len(deals) == 1
    assert deals[0]["image_url"] is None
    assert deals[0]["local_image_url"] is None

    # 2. Deterministic fallback chat without OpenRouter API key
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    res = client.post(
        "/api/chat",
        json={"message": "Buscar laptops Lenovo en Arequipa"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "local_fallback"
    assert "search_deals" in body["used_tools"]
    assert len(body["products"]) == 1
    assert body["products"][0]["dist_sku"] == "NBLEN82YU00X6LM"
    sid = body["session_id"]

    # 2b. Quota follow-up while context_listing_id is pinned must NOT be hijacked by SKU context
    quota_res = client.post(
        "/api/chat",
        json={
            "session_id": sid,
            "message": "Cuál es el estado actual de cuota Deltron",
            "context_listing_id": deals[0]["id"],
            "context_sku": "NBLEN82YU00X6LM",
        },
    )
    assert quota_res.status_code == 200
    assert "get_sync_and_quota_status" in quota_res.json()["used_tools"]
    assert "Ventana de 4 horas" in quota_res.json()["reply"]

    # Session persisted and retrievable (4 messages across 2 turns)
    sess_resp = client.get(f"/api/chat/sessions/{sid}")
    assert sess_resp.status_code == 200
    assert len(sess_resp.json()["messages"]) == 4

    # 3. Simulated OpenRouter tool-calling loop with valid tool execution
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-test-fake-key")

    call_count = {"n": 0}

    class FakeResp:
        def __init__(self, payload: dict):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    async def fake_async_post(self, url, headers=None, json=None):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return FakeResp(
                {
                    "model": "openai/gpt-6-luna",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "search_deals",
                                            "arguments": '{"query": "Lenovo", "hub": "arequipa", "min_score": 0}',
                                        },
                                    }
                                ],
                            }
                        }
                    ],
                }
            )
        return FakeResp(
            {
                "model": "openai/gpt-6-luna",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "La mejor opción en Arequipa es la Lenovo V15 (`NBLEN82YU00X6LM`) a $430.50 USD + IGV con 20 unidades en tienda.",
                        }
                    }
                ],
            }
        )

    import httpx

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_async_post)

    res2 = client.post(
        "/api/chat",
        json={"session_id": sid, "message": "Cuál conviene en Arequipa?"},
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["mode"] == "openrouter"
    assert body2["model"] == "openai/gpt-6-luna"
    assert "search_deals" in body2["used_tools"]
    assert "NBLEN82YU00X6LM" in body2["reply"]
    assert len(body2["products"]) == 1
    assert any(a["type"] == "open_sku" for a in body2["actions"])

    # Cleanup session works
    del_resp = client.delete(f"/api/chat/sessions/{sid}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/chat/sessions/{sid}").status_code == 404


def test_chat_tool_actions_markdown_normalization_and_live_verification(monkeypatch):
    from app.connectors.deltron import DeltronClient
    from app.db.models import AlertRule
    from app.services.chat_service import _normalize_markdown
    from app.services.chat_tools import execute_tool_call

    broken_md = (
        "| Producto | Precio |\n\n"
        "|---|---:|\n\n"
        "| RAM 16GB | $60.50 |"
    )
    fixed_md = _normalize_markdown(broken_md)
    assert "\n\n" not in fixed_md
    assert fixed_md.splitlines() == [
        "| Producto | Precio |",
        "|---|---:|",
        "| RAM 16GB | $60.50 |",
    ]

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
                    dist_sku="ME16RAMDDR5",
                    part_number="KF556C40BB-16",
                    brand_raw="KINGSTON",
                    title="Memoria RAM Fury 16GB DDR5",
                    category_name="MEMORIAS RAM",
                    price_regular=95.0,
                    price_promo=68.0,
                    promo_text="Super Promo RAM DDR5",
                    stock_arequipa=4,
                    stock_lima=10,
                )
            ],
            allow_llm_classification=False,
        )
        rule = AlertRule(name="RAM Top", min_deal_score=65, is_active=True, unit_deals_only=True, channel="in_app")
        db.add(rule)
        db.commit()
        db.refresh(rule)

        # 1. priority_only search tool + RAM/GPU flag
        sr_res, sr_items, _ = execute_tool_call(
            db, "search_deals", {"priority_only": True, "hub": "arequipa", "min_score": 0}
        )
        assert sr_res["total_matches"] == 1
        assert sr_items[0]["is_high_priority"] is True
        listing_id = sr_items[0]["id"]

        # 2. get_product_detail exposes stock_summary
        det_res, _, _ = execute_tool_call(db, "get_product_detail", {"listing_id": listing_id})
        assert det_res["product"]["stock_summary"]["current_total"] == 14

        # 3. verify_product_live updates price/stock and emits refresh/open_sku UI actions
        monkeypatch.setattr(
            DeltronClient,
            "fetch_live_sku",
            lambda self, _db, sku: {
                "sku": sku,
                "price_regular": 95.0,
                "price_promo": 62.0,
                "has_promo": True,
                "stock_arequipa": 7,
                "stock_lima": 12,
                "stock_other": 0,
                "stock_total": 19,
                "warehouses": [],
            },
        )
        live_res, live_items, live_actions = execute_tool_call(
            db, "verify_product_live", {"listing_id": listing_id}
        )
        assert live_res["ok"] is True
        assert live_res["current"]["effective_price"] == 62.0
        assert live_res["current"]["stock_arequipa"] == 7
        assert live_items[0]["stock_total"] == 19
        assert any(a["type"] == "refresh_dashboard" for a in live_actions)
        assert any(a["type"] == "open_sku" for a in live_actions)

        # 4. get_alerts_and_rules + toggle_or_update_alert_rule
        al_res, _, _ = execute_tool_call(db, "get_alerts_and_rules", {})
        assert len(al_res["rules"]) == 2
        assert any(r["name"] == "RAM Top" for r in al_res["rules"])
        upd_res, _, upd_actions = execute_tool_call(
            db, "toggle_or_update_alert_rule", {"rule_id": rule.id, "min_deal_score": 55, "is_active": False}
        )
        assert upd_res["ok"] is True
        assert upd_res["rule"]["min_deal_score"] == 55
        assert upd_res["rule"]["is_active"] is False
        assert any(a["type"] == "refresh_dashboard" for a in upd_actions)

        # 5. suggest_dashboard_filter
        flt_res, _, flt_actions = execute_tool_call(
            db,
            "suggest_dashboard_filter",
            {"priority_only": True, "hub": "arequipa", "min_score": 40, "label": "Ver RAM en Arequipa"},
        )
        assert flt_res["ok"] is True
        assert flt_actions[0]["type"] == "apply_filter"
        assert flt_actions[0]["payload"]["priority_only"] is True
