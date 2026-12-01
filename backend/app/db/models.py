"""Relational and time-series database schema for distributor price intelligence."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Distributor(Base):
    __tablename__ = "distributors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    tax_included: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class MasterProduct(Base):
    """Canonical product entity shared across distributors via Brand + normalized MPN."""

    __tablename__ = "master_products"
    __table_args__ = (
        UniqueConstraint("brand_normalized", "mpn_normalized", name="uq_master_brand_mpn"),
        Index("ix_master_mpn_norm", "mpn_normalized"),
        Index("ix_master_upc", "ean_upc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    brand_normalized: Mapped[str] = mapped_column(String(80), nullable=False)
    mpn_normalized: Mapped[str] = mapped_column(String(120), nullable=False)
    mpn_raw: Mapped[str] = mapped_column(String(120), nullable=False)
    ean_upc: Mapped[str | None] = mapped_column(String(32), nullable=True)
    canonical_name: Mapped[str] = mapped_column(String(500), nullable=False)
    category_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    category_tier: Mapped[str] = mapped_column(String(32), default="core", nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    listings: Mapped[list["DistributorListing"]] = relationship(back_populates="master_product")


class DistributorListing(Base):
    """A distributor-specific SKU with denormalized latest snapshot fields for fast filtering."""

    __tablename__ = "distributor_listings"
    __table_args__ = (
        UniqueConstraint("distributor_id", "dist_sku", name="uq_dist_sku"),
        Index("ix_listing_deal_score", "latest_deal_score"),
        Index("ix_listing_category_tier", "category_tier"),
        Index("ix_listing_part_number", "part_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    distributor_id: Mapped[int] = mapped_column(ForeignKey("distributors.id"), nullable=False)
    master_product_id: Mapped[int | None] = mapped_column(ForeignKey("master_products.id"), nullable=True)

    dist_sku: Mapped[str] = mapped_column(String(80), nullable=False)
    mini_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    part_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    brand_raw: Mapped[str | None] = mapped_column(String(120), nullable=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description_small: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    subcategory_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    category_tier: Mapped[str] = mapped_column(String(32), default="accessories_other", nullable=False)
    use_type_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    condition_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    warranty: Mapped[str | None] = mapped_column(String(120), nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Latest metrics for O(1) dashboard queries
    latest_price_regular: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_price_promo: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_effective_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_fx_rate_pen: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_promo_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    latest_promo_min_qty: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    latest_promo_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_stock_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_stock_arequipa: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_stock_lima: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_stock_other: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_warehouses_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    latest_transit_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    latest_deal_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_score_breakdown: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    latest_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    distributor: Mapped["Distributor"] = relationship()
    master_product: Mapped["MasterProduct | None"] = relationship(back_populates="listings")
    snapshots: Mapped[list["PriceSnapshot"]] = relationship(back_populates="listing", cascade="all, delete-orphan")
    product_image: Mapped["ProductImage | None"] = relationship(
        back_populates="listing", uselist=False, cascade="all, delete-orphan"
    )


class SyncRun(Base):
    """Audit log of every catalog / live SKU sync run (also powers quota accounting)."""

    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    distributor_code: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="running", nullable=False)
    items_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_in_stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    promos_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    top_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PriceSnapshot(Base):
    """Time-series price, promo, and stock snapshot per listing."""

    __tablename__ = "price_snapshots"
    __table_args__ = (Index("ix_snapshot_listing_time", "listing_id", "captured_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("distributor_listings.id"), nullable=False)
    sync_run_id: Mapped[int | None] = mapped_column(ForeignKey("sync_runs.id"), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    fx_rate_pen: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_regular: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_promo: Mapped[float | None] = mapped_column(Float, nullable=True)
    effective_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    promo_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    promo_min_qty: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    promo_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    stock_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stock_arequipa: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stock_lima: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stock_other: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deal_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score_breakdown_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    listing: Mapped["DistributorListing"] = relationship(back_populates="snapshots")


class PromoClassificationCache(Base):
    """Caches promo description classifications (regex + OpenRouter gpt-6-luna) by SHA-256 text hash."""

    __tablename__ = "promo_classification_cache"

    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    promo_type: Mapped[str] = mapped_column(String(32), nullable=False)
    min_qty: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    gift_description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    combo_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    classified_by: Mapped[str] = mapped_column(String(80), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AlertRule(Base):
    """Configurable filtering and notification thresholds."""

    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    min_deal_score: Mapped[int] = mapped_column(Integer, default=65, nullable=False)
    require_arequipa_or_lima: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    unit_deals_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allowed_tiers_json: Mapped[list] = mapped_column(JSON, default=lambda: ["core", "extended", "software"], nullable=False)
    keywords_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default="both", nullable=False)
    cooldown_hours: Mapped[int] = mapped_column(Integer, default=72, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SentAlert(Base):
    """In-app alert feed and WhatsApp delivery/cooldown ledger."""

    __tablename__ = "sent_alerts"
    __table_args__ = (Index("ix_sent_alert_listing_time", "listing_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("distributor_listings.id"), nullable=False)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("alert_rules.id"), nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    deal_score: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    message_body: Mapped[str] = mapped_column(Text, nullable=False)
    llm_insight: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="sent", nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    listing: Mapped["DistributorListing"] = relationship()


class ApiTokenCache(Base):
    """Persists OAuth / Bearer tokens in PostgreSQL across process restarts."""

    __tablename__ = "api_token_cache"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    meta_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class ProductImage(Base):
    """Cached local product image metadata recovered from distributor or web lookup."""

    __tablename__ = "product_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("distributor_listings.id"), unique=True, nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    local_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    listing: Mapped["DistributorListing"] = relationship(back_populates="product_image")


class ChatSession(Base):
    """Multi-turn conversational assistant thread."""

    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="Nueva consulta", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.id",
    )


class ChatMessage(Base):
    """Individual user or assistant turn persisted with structured product rows."""

    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_msg_session_id", "session_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(120), nullable=True)
    used_tools_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    products_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    session: Mapped["ChatSession"] = relationship(back_populates="messages")


class UserInteractionEvent(Base):
    """Append-only implicit feedback log (views, dwell time, live checks, clicks, searches)."""

    __tablename__ = "user_interaction_events"
    __table_args__ = (
        Index("ix_user_event_profile_time", "profile_key", "created_at"),
        Index("ix_user_event_listing", "listing_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_key: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    listing_id: Mapped[int | None] = mapped_column(ForeignKey("distributor_listings.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    surface: Mapped[str] = mapped_column(String(32), default="opportunities", nullable=False)
    dwell_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    listing: Mapped["DistributorListing | None"] = relationship()


class UserPreferenceFeature(Base):
    """Time-decayed implicit affinity weights aggregated by hardware/market feature."""

    __tablename__ = "user_preference_features"
    __table_args__ = (
        UniqueConstraint("profile_key", "feature_type", "feature_value", name="uq_pref_profile_feature"),
        Index("ix_pref_profile_type", "profile_key", "feature_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_key: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    feature_type: Mapped[str] = mapped_column(String(32), nullable=False)
    feature_value: Mapped[str] = mapped_column(String(160), nullable=False)
    raw_weight: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    decayed_weight: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    interaction_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_interacted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class UserProductAffinity(Base):
    """Per-listing accumulated interaction counters and decayed user interest."""

    __tablename__ = "user_product_affinity"
    __table_args__ = (
        UniqueConstraint("profile_key", "listing_id", name="uq_user_prod_affinity"),
        Index("ix_user_prod_interest", "profile_key", "decayed_interest"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_key: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    listing_id: Mapped[int] = mapped_column(ForeignKey("distributor_listings.id"), nullable=False)
    view_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    live_verify_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    external_click_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    chat_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_dwell_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    decayed_interest: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    last_interacted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    listing: Mapped["DistributorListing"] = relationship()
