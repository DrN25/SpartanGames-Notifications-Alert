"""Read-only probe script to fetch and profile Deltron Partner API payloads.

Caches the 24h Bearer token and downloaded JSON files under `data/` so repeated
analysis runs do not waste account rate limits.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import statistics
import sys
import time
import urllib.error
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"
DATA_DIR = ROOT_DIR / "data"
TOKEN_CACHE_PATH = DATA_DIR / "deltron_token.json"

ENDPOINTS = {
    "catalogo": ("/api/catalogo", "deltron_catalogo_raw.json", 300),
    "promociones": ("/api/promociones", "deltron_promociones_raw.json", 60),
    "inicio_dia": ("/api/inicio-dia", "deltron_inicio_dia_raw.json", 120),
}


def load_dotenv(path: Path) -> None:
    """Populate os.environ from a simple .env file without external dependencies."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def request_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    timeout: int = 60,
) -> tuple[int, dict, int]:
    """Execute an HTTP request with gzip support and return (status, parsed_json, raw_bytes)."""
    req_headers = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "User-Agent": "NotificationsAlert-Probe/0.1",
    }
    if headers:
        req_headers.update(headers)

    body_bytes = None
    if payload is not None:
        body_bytes = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            wire_size = len(raw)
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return resp.status, json.loads(raw.decode("utf-8")), wire_size
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            if exc.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"raw_error": raw.decode("utf-8", errors="replace")}
        return exc.code, parsed, len(raw)


def get_token(base_url: str, api_key: str, api_secret: str) -> str:
    """Return a cached valid Bearer token or request a new one via POST /api/auth/token."""
    if TOKEN_CACHE_PATH.exists():
        cached = json.loads(TOKEN_CACHE_PATH.read_text(encoding="utf-8"))
        expires_at_raw = cached.get("expires_at")
        token = cached.get("token")
        if token and expires_at_raw:
            expires_at = datetime.fromisoformat(expires_at_raw)
            if expires_at > datetime.now(timezone.utc).astimezone(expires_at.tzinfo):
                remaining = int((expires_at - datetime.now(timezone.utc).astimezone(expires_at.tzinfo)).total_seconds())
                if remaining > 120:
                    print(f"[auth] Reusing cached Bearer token (expires in {remaining}s, ip={cached.get('client_ip')})")
                    return token

    url = f"{base_url.rstrip('/')}/api/auth/token"
    status, data, _ = request_json(
        url,
        method="POST",
        payload={"api_key": api_key, "api_secret": api_secret},
        timeout=30,
    )
    if status != 200 or data.get("status") != "ok":
        raise RuntimeError(f"Auth failed (HTTP {status}): {json.dumps(data, ensure_ascii=False)}")

    result = data["result"]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_CACHE_PATH.write_text(
        json.dumps(
            {
                "token": result["token"],
                "expires_at": result.get("expires_at"),
                "expires_in": result.get("expires_in"),
                "client_ip": result.get("client_ip"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"[auth] Token acquired (expires_in={result.get('expires_in')}s, "
        f"client_ip={result.get('client_ip')})"
    )
    return result["token"]


def fetch_endpoint(name: str, base_url: str, token: str, force: bool) -> dict:
    """Fetch endpoint JSON or load today's cached file from data/."""
    path, filename, timeout = ENDPOINTS[name]
    out_path = DATA_DIR / filename
    if out_path.exists() and not force:
        print(f"[{name}] Using cached file {out_path} ({out_path.stat().st_size / 1024:.1f} KB)")
        return json.loads(out_path.read_text(encoding="utf-8"))

    url = f"{base_url.rstrip('/')}{path}"
    started = time.perf_counter()
    status, data, wire_bytes = request_json(
        url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=timeout,
    )
    elapsed = time.perf_counter() - started
    if status != 200 or data.get("status") != "ok":
        raise RuntimeError(f"GET {path} failed (HTTP {status}): {json.dumps(data, ensure_ascii=False)}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, ensure_ascii=False)
    out_path.write_text(serialized, encoding="utf-8")
    print(
        f"[{name}] HTTP 200 in {elapsed:.2f}s | wire={wire_bytes / 1024:.1f} KB "
        f"| json={len(serialized.encode('utf-8')) / (1024 * 1024):.2f} MB -> {out_path}"
    )
    return data


def unwrap_items(payload: dict) -> tuple[dict, list[dict]]:
    """Extract metadata dict and list of item dicts from a Deltron API response."""
    result = payload.get("result", payload)
    if isinstance(result, list):
        return {}, result
    if isinstance(result, dict):
        for key in ("items", "productos", "promociones", "data"):
            if isinstance(result.get(key), list):
                meta = {k: v for k, v in result.items() if k != key}
                return meta, result[key]
    return {"raw_type": type(result).__name__}, []


def summarize_catalog(name: str, payload: dict) -> None:
    """Print structural, field-coverage, category, brand, price, and stock stats."""
    meta, items = unwrap_items(payload)
    print(f"\n=== {name.upper()} SUMMARY ===")
    print(f"Root meta keys: {meta}")
    print(f"Total records: {len(items)}")
    if not items:
        return

    all_keys = sorted({k for item in items if isinstance(item, dict) for k in item.keys()})
    print(f"Item keys ({len(all_keys)}): {all_keys}")

    with_mpn = sum(1 for x in items if x.get("part_number"))
    with_promo_flag = sum(1 for x in items if x.get("promocion_activa"))
    with_price_promo = sum(1 for x in items if x.get("price_promo") not in (None, "", 0, "0", "0.00"))

    prices = []
    for x in items:
        try:
            p = float(x.get("price") or 0)
            if p > 0:
                prices.append(p)
        except (TypeError, ValueError):
            pass

    print(
        f"Coverage -> part_number: {with_mpn}/{len(items)} | "
        f"promocion_activa: {with_promo_flag} | price_promo>0: {with_price_promo}"
    )
    if prices:
        print(
            f"USD prices (excl IGV) -> count={len(prices)}, min=${min(prices):.2f}, "
            f"median=${statistics.median(prices):.2f}, max=${max(prices):.2f}"
        )

    categories = Counter((x.get("category_name") or x.get("category_id") or "N/A") for x in items)
    brands = Counter((x.get("brand_name") or x.get("brand_id") or "N/A") for x in items)
    print("Top 12 categories:", categories.most_common(12))
    print("Top 12 brands:", brands.most_common(12))

    # Inspect warehouse coverage and stock
    wh_counts = Counter()
    in_stock_total = 0
    for x in items:
        stock_obj = x.get("stock")
        almacenes = stock_obj.get("almacenes", []) if isinstance(stock_obj, dict) else (stock_obj if isinstance(stock_obj, list) else [])
        item_qty = 0
        for wh in almacenes:
            if isinstance(wh, dict):
                raw_qty = wh.get("cantidad")
                try:
                    qty = int(float(str(raw_qty).lstrip(">").strip() or 0))
                except (TypeError, ValueError):
                    qty = 0
                if qty > 0:
                    wh_counts[f"{wh.get('almacen_id')}:{wh.get('almacen_name')}"] += 1
                    item_qty += qty
        if item_qty > 0:
            in_stock_total += 1
    if wh_counts:
        print(f"Items with stock > 0: {in_stock_total}/{len(items)}")
        print("Warehouses (items with qty>0):", wh_counts.most_common(15))

    sample = dict(items[0])
    if isinstance(sample.get("specs"), dict) and "specs_all_html" in sample["specs"]:
        sample["specs"] = {**sample["specs"], "specs_all_html": "<truncated>"}
    print("Sample item[0]:", json.dumps(sample, ensure_ascii=False, indent=2)[:1800])


def summarize_promos(payload: dict) -> None:
    """Print summary for GET /api/promociones."""
    meta, items = unwrap_items(payload)
    print("\n=== PROMOCIONES SUMMARY ===")
    print(f"Root meta keys: {meta}")
    print(f"Total promos: {len(items)}")
    if not items:
        return
    all_keys = sorted({k for item in items if isinstance(item, dict) for k in item.keys()})
    print(f"Promo keys ({len(all_keys)}): {all_keys}")
    print("Sample promo[0]:", json.dumps(items[0], ensure_ascii=False, indent=2)[:1200])


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Deltron Partner API payloads.")
    parser.add_argument("--force", action="store_true", help="Re-fetch endpoints even if cached in data/")
    parser.add_argument(
        "--only",
        nargs="+",
        choices=list(ENDPOINTS.keys()),
        default=["catalogo", "promociones", "inicio_dia"],
        help="Subset of endpoints to fetch",
    )
    args = parser.parse_args()

    load_dotenv(ENV_PATH)
    base_url = os.environ.get("DELTRON_BASE_URL", "https://api.deltron.com.pe/vadhsgytGn/partner-service")
    api_key = os.environ.get("DELTRON_API_KEY", "").strip()
    api_secret = os.environ.get("DELTRON_API_SECRET", "").strip()

    if not api_key or not api_secret:
        print(
            "Missing DELTRON_API_KEY or DELTRON_API_SECRET in .env.\n"
            f"Please fill {ENV_PATH} and re-run.",
            file=sys.stderr,
        )
        return 1

    token = get_token(base_url, api_key, api_secret)
    for ep in args.only:
        data = fetch_endpoint(ep, base_url, token, force=args.force)
        if ep in ("catalogo", "inicio_dia"):
            summarize_catalog(ep, data)
        else:
            summarize_promos(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
