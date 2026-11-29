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
    from app.config import get_settings

    settings = get_settings()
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

    # Cleanup session works
    del_resp = client.delete(f"/api/chat/sessions/{sid}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/chat/sessions/{sid}").status_code == 404
