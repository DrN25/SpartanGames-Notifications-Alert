"""FastAPI application entrypoint with DB initialization and daily scheduled syncs."""

from contextlib import asynccontextmanager
import threading
import time
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_alerts import router as alerts_router
from app.api.routes_catalog import router as catalog_router
from app.api.routes_chat import router as chat_router
from app.api.routes_deals import router as deals_router
from app.api.routes_images import router as images_router
from app.api.routes_preferences import router as preferences_router
from app.api.routes_sync import router as sync_router
from app.config import get_settings
from app.db.session import SessionLocal, init_db
from app.services.sync_service import (
    ensure_seed_data,
    run_catchup_sync_if_missed,
    sync_deltron,
    sync_ingram,
)

scheduler = BackgroundScheduler(timezone="America/Lima")
DAILY_SYNC_CRON = CronTrigger(hour="8,20", minute=0, timezone="America/Lima")


def _scheduled_daily_sync() -> None:
    """Run scheduled catalog sync for configured distributors."""
    with SessionLocal() as db:
        try:
            sync_deltron(db, trigger_type="cron")
        except Exception as exc:
            print(f"[cron] Deltron sync skipped/failed: {exc}")
        try:
            sync_ingram(db, trigger_type="cron")
        except Exception as exc:
            print(f"[cron] Ingram sync skipped/failed: {exc}")


def _startup_catchup_worker() -> None:
    """Wait briefly after startup so HTTP server binds immediately, then catch up missed 8am/8pm sync."""
    time.sleep(2.5)
    with SessionLocal() as db:
        try:
            res = run_catchup_sync_if_missed(db)
            print(f"[catchup] Startup sync check: {res}")
        except Exception as exc:
            print(f"[catchup] Failed: {exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with SessionLocal() as db:
        ensure_seed_data(db)

    settings = get_settings()
    if settings.enable_scheduler:
        # 08:00 AM and 08:00 PM Lima/Arequipa time (uses 2 of 8 daily Deltron catalog calls)
        scheduler.add_job(
            _scheduled_daily_sync,
            DAILY_SYNC_CRON,
            id="daily_catalog_sync",
            replace_existing=True,
        )
        scheduler.start()
        threading.Thread(target=_startup_catchup_worker, daemon=True, name="argos-catchup-sync").start()
    try:
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Notifications Alert — IT Distributor Deal Monitor",
        version="0.1.0",
        lifespan=lifespan,
    )
    cors_origins = [
        o.strip() for o in settings.frontend_origin.split(",") if o.strip()
    ] + ["http://localhost:3000", "http://127.0.0.1:3000"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(dict.fromkeys(cors_origins)),
        allow_origin_regex=r"https://.*\.netlify\.app",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(deals_router)
    app.include_router(catalog_router)
    app.include_router(sync_router)
    app.include_router(alerts_router)
    app.include_router(chat_router)
    app.include_router(images_router)
    app.include_router(preferences_router)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
