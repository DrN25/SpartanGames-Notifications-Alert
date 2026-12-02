export interface ScoreBreakdown {
  discount_pts?: number;
  arbitrage_pts?: number;
  promo_pts?: number;
  logistics_pts?: number;
  category_pts?: number;
  promo_drop_pct?: number;
  hist_drop_pct?: number;
  arbitrage_pct?: number;
  logistics_hub?: string;
  high_priority?: boolean;
}

export interface CompetitorOffer {
  listing_id: number;
  distributor: string;
  dist_sku: string;
  effective_price: number | null;
  stock_total: number;
}

export interface PriceChangeSignal {
  status: "dropped" | "unchanged" | "increased";
  delta_usd: number;
  delta_pct: number;
  ref_price: number | null;
  ref_date_lima: string | null;
  changed_at_lima: string | null;
  points_count: number;
}

export interface DealItem {
  id: number;
  distributor: string;
  dist_sku: string;
  mini_code: string | null;
  part_number: string | null;
  brand: string | null;
  title: string;
  description_small: string | null;
  category_name: string | null;
  subcategory_name: string | null;
  category_tier: "core" | "extended" | "software" | "accessories_other";
  is_high_priority?: boolean;
  condition_name: string | null;
  warranty: string | null;
  url: string | null;
  image_url: string | null;
  local_image_url?: string | null;
  image_source?: string | null;
  price_regular: number | null;
  price_promo: number | null;
  effective_price: number | null;
  fx_rate_pen: number | null;
  promo_type: string | null;
  promo_min_qty: number;
  promo_text: string | null;
  stock_total: number;
  stock_arequipa: number;
  stock_lima: number;
  stock_other: number;
  warehouses: Array<{ almacen_id: string; almacen_name: string; cantidad: number; hay_mas?: boolean }>;
  transit: Array<{ fecha_llegada_estimada: string; disponible: number }>;
  deal_score: number;
  preference_score?: number;
  recommended_score?: number;
  preference_reasons?: string[];
  user_views?: number;
  score_breakdown: ScoreBreakdown;
  synced_at: string | null;
  competitor: CompetitorOffer | null;
  price_trend?: number[];
  price_trend_dates?: string[];
  price_change?: PriceChangeSignal | null;
  stock_trend?: number[];
  aqp_trend?: number[];
}

export interface PreferenceFeatureStat {
  name: string;
  weight: number;
  share_pct: number;
}

export interface PreferenceProfileSummary {
  profile_key: string;
  total_events: number;
  effective_interactions: number;
  confidence_pct: number;
  preferred_hub: string | null;
  top_categories: PreferenceFeatureStat[];
  top_brands: PreferenceFeatureStat[];
  top_keywords: PreferenceFeatureStat[];
  top_price_bands: PreferenceFeatureStat[];
  recent_searches: Array<{
    query: string;
    hub?: string | null;
    count: number;
    latest_event_id: number;
    last_searched_at: string;
  }>;
  top_watched_products: Array<{
    listing_id: number;
    dist_sku: string;
    title: string;
    effective_price: number | null;
    deal_score: number;
    view_count: number;
    live_verify_count: number;
    external_click_count: number;
    total_dwell_seconds: number;
    decayed_interest: number;
  }>;
  recent_events: Array<{
    id: number;
    event_type: string;
    surface: string;
    dwell_seconds: number;
    weight: number;
    listing_id: number | null;
    dist_sku: string | null;
    title: string | null;
    query_text?: string | null;
    created_at: string;
  }>;
}

export interface DashboardStats {
  total_skus: number;
  in_stock: number;
  arequipa_in_stock: number;
  lima_in_stock: number;
  unit_deals: number;
  high_score_deals: number;
  high_priority_in_stock?: number;
  cross_matched_products: number;
  categories: Array<{ name: string; count: number }>;
}

export interface HistoryPoint {
  captured_at: string;
  price_regular: number | null;
  price_promo: number | null;
  effective_price: number | null;
  stock_total: number;
  stock_arequipa: number;
  stock_lima: number;
  stock_other?: number;
  deal_score: number;
}

export interface StockSummary {
  points_count: number;
  current_total: number;
  current_arequipa: number;
  current_lima: number;
  min_total: number;
  max_total: number;
  delta_total_vs_prev: number | null;
  delta_aqp_vs_prev: number | null;
  delta_lima_vs_prev: number | null;
}

export interface PriceSummary {
  points_count: number;
  min_effective: number | null;
  max_effective: number | null;
  avg_effective: number | null;
  drop_vs_first_pct: number | null;
}

export interface SyncStatusResponse {
  deltron: {
    configured: boolean;
    quota: {
      used_24h: number;
      limit_24h: number;
      remaining_24h: number;
      used_4h: number;
      limit_4h: number;
      remaining_4h: number;
      can_sync_catalog: boolean;
      next_4h_reset_at: string | null;
      next_24h_reset_at: string | null;
      last_api_sync_at: string | null;
      last_analysis_at: string | null;
      has_local_cache: boolean;
      local_cache_updated_at: string | null;
      scheduler_enabled: boolean;
      scheduled_hours_lima?: number[];
      last_scheduled_slot_at?: string | null;
      next_scheduled_sync_at: string | null;
      server_time: string;
    };
  };
  ingram: {
    configured: boolean;
    env: string;
    customer_number: string;
  };
  recent_runs: Array<{
    id: number;
    distributor: string;
    trigger_type: string;
    endpoint: string;
    status: string;
    items_fetched: number;
    items_in_stock: number;
    promos_found: number;
    top_score: number;
    error_message: string | null;
    started_at: string;
  }>;
}

export interface AlertRule {
  id: number;
  name: string;
  min_deal_score: number;
  require_arequipa_or_lima: boolean;
  unit_deals_only: boolean;
  allowed_tiers_json: string[];
  keywords_json: string[];
  channel: "in_app" | "whatsapp" | "both";
  cooldown_hours: number;
  is_active: boolean;
}

export interface SentAlert {
  id: number;
  listing_id: number;
  channel: string;
  deal_score: number;
  effective_price: number | null;
  title: string;
  message_body: string;
  llm_insight: string | null;
  status: string;
  is_read: boolean;
  created_at: string;
}

export interface ChatProductItem {
  id: number;
  distributor: string;
  dist_sku: string;
  part_number: string | null;
  brand: string | null;
  title: string;
  category_name: string | null;
  is_high_priority?: boolean;
  effective_price: number | null;
  price_regular: number | null;
  fx_rate_pen: number | null;
  promo_type: string | null;
  promo_min_qty: number;
  promo_text: string | null;
  stock_arequipa: number;
  stock_lima: number;
  stock_total: number;
  deal_score: number;
  preference_score?: number;
  recommended_score?: number;
  url: string | null;
  image_url: string | null;
  local_image_url: string | null;
}

export interface ChatActionItem {
  type: "open_sku" | "apply_filter" | "open_sync_modal" | "navigate" | "send_prompt" | "refresh_dashboard";
  label: string;
  payload: Record<string, unknown>;
}

export interface ChatTurnResponse {
  session_id: string;
  message_id: number;
  reply: string;
  mode: "openrouter" | "local_fallback";
  model: string;
  used_tools: string[];
  tool_labels?: Record<string, string>;
  products: ChatProductItem[];
  actions?: ChatActionItem[];
  fallback_reason: string | null;
  created_at: string;
}

export interface ImageStatsResponse {
  total_listings: number;
  total_cached: number;
  deals_40_plus: number;
  deals_40_plus_cached: number;
  storage_bytes: number;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    cache: "no-store",
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || `Error HTTP ${resp.status}`);
  }
  return resp.json();
}

export const api = {
  getStats: () => apiFetch<DashboardStats>("/api/deals/stats"),
  getDeals: (params: Record<string, string | number | boolean>, signal?: AbortSignal) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== "" && v !== undefined && v !== null) sp.set(k, String(v));
    });
    return apiFetch<{ total: number; profile_confidence_pct?: number; items: DealItem[] }>(
      `/api/deals?${sp.toString()}`,
      signal ? { signal } : undefined
    );
  },
  searchCatalog: (params: Record<string, string | number | boolean>, signal?: AbortSignal) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== "" && v !== undefined && v !== null) sp.set(k, String(v));
    });
    return apiFetch<{ total: number; profile_confidence_pct?: number; items: DealItem[] }>(
      `/api/catalog?${sp.toString()}`,
      signal ? { signal } : undefined
    );
  },
  getListingDetail: (id: number) =>
    apiFetch<{
      item: DealItem;
      history: HistoryPoint[];
      stock_summary?: StockSummary;
      price_summary?: PriceSummary;
      cross_distributor_matches: DealItem[];
    }>(`/api/catalog/${id}`),
  getSyncStatus: () => apiFetch<SyncStatusResponse>("/api/sync/status"),
  triggerDeltronSync: (useCache = false) =>
    apiFetch<{ items_fetched: number; top_score: number; alerts_created: number }>(
      `/api/sync/deltron?use_cache=${useCache}`,
      { method: "POST" }
    ),
  triggerIngramSync: () =>
    apiFetch<{ items_fetched: number; top_score: number }>("/api/sync/ingram", { method: "POST" }),
  refreshLiveSku: (listingId: number) =>
    apiFetch<{ distributor: string; live: Record<string, unknown> }>(`/api/sync/live/${listingId}`, {
      method: "POST",
    }),
  getInbox: () => apiFetch<{ unread_count: number; items: SentAlert[] }>("/api/alerts/inbox"),
  markRead: (id: number) => apiFetch<{ ok: boolean }>(`/api/alerts/inbox/${id}/read`, { method: "POST" }),
  getRules: () => apiFetch<AlertRule[]>("/api/alerts/rules"),
  updateRule: (id: number, body: Partial<AlertRule>) =>
    apiFetch<{ ok: boolean }>(`/api/alerts/rules/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  getIntegrations: () =>
    apiFetch<{
      openrouter: { configured: boolean; model: string };
      whatsapp: { configured: boolean; recipient_configured: boolean };
    }>("/api/alerts/integrations"),
  testWhatsApp: (message: string, recipient?: string) =>
    apiFetch<{ sent: boolean; status: string; preview?: string; error?: unknown }>(
      "/api/alerts/whatsapp/test",
      { method: "POST", body: JSON.stringify({ message, recipient: recipient || null }) }
    ),
  sendChat: (payload: {
    session_id?: string | null;
    message: string;
    context_listing_id?: number | null;
    context_sku?: string | null;
  }) =>
    apiFetch<ChatTurnResponse>("/api/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getChatSession: (sessionId: string) =>
    apiFetch<{
      session_id: string;
      title: string;
      messages: Array<{
        id: number;
        role: "user" | "assistant";
        content: string;
        mode: string | null;
        model: string | null;
        used_tools: string[];
        tool_labels?: Record<string, string>;
        products: ChatProductItem[];
        actions?: ChatActionItem[];
        created_at: string;
      }>;
    }>(`/api/chat/sessions/${encodeURIComponent(sessionId)}`),
  deleteChatSession: (sessionId: string) =>
    apiFetch<{ ok: boolean }>(`/api/chat/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    }),
  getImageStats: () => apiFetch<ImageStatsResponse>("/api/images/stats"),
  enrichOfferImages: (minScore = 40, limit = 20) =>
    apiFetch<{
      processed: number;
      cached: number;
      from_distributor: number;
      from_web: number;
      failed: number;
      total_cached_now: number;
    }>(`/api/images/enrich?min_score=${minScore}&limit=${limit}`, { method: "POST" }),
  fetchSingleImage: (listingId: number, force = false) =>
    apiFetch<{
      listing_id: number;
      status: string;
      source_type: string;
      local_image_url: string | null;
      width: number | null;
      height: number | null;
      size_bytes: number | null;
      error_message: string | null;
    }>(`/api/images/fetch/${listingId}?force=${force}`, { method: "POST" }),
  trackInteraction: (
    payload: {
      event_type:
        | "view_detail"
        | "tab_switch"
        | "dwell_detail"
        | "image_fetch"
        | "chat_pin"
        | "chat_ask"
        | "live_verify"
        | "external_click"
        | "search_filter";
      listing_id?: number | null;
      dwell_seconds?: number;
      surface?: string;
      metadata?: Record<string, unknown>;
    },
    keepalive = false
  ) =>
    fetch("/api/preferences/track", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      keepalive,
    })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null),
  getPreferenceProfile: () => apiFetch<PreferenceProfileSummary>("/api/preferences/profile"),
  resetPreferenceProfile: () =>
    apiFetch<{ ok: boolean }>("/api/preferences/profile", { method: "DELETE" }),
  deleteSearchHistory: (query?: string) => {
    const qs = query ? `?query=${encodeURIComponent(query)}` : "";
    return apiFetch<{ ok: boolean; deleted: number }>(`/api/preferences/searches${qs}`, {
      method: "DELETE",
    });
  },
  deletePreferenceEvent: (eventId: number) =>
    apiFetch<{ ok: boolean; deleted: number }>(`/api/preferences/events/${eventId}`, {
      method: "DELETE",
    }),
  deleteWatchedProduct: (listingId: number) =>
    apiFetch<{ ok: boolean; deleted: number }>(`/api/preferences/products/${listingId}`, {
      method: "DELETE",
    }),
  deletePreferenceFeature: (
    featureType: "category" | "subcategory" | "brand" | "keyword" | "price_band" | "hub",
    featureValue: string
  ) =>
    apiFetch<{ ok: boolean; deleted: number }>(
      `/api/preferences/features?feature_type=${encodeURIComponent(featureType)}&feature_value=${encodeURIComponent(featureValue)}`,
      { method: "DELETE" }
    ),
};
