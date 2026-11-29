# Guía Completa de Arquitectura y Lógica del Backend (`Argos Deal Hunter`)

Este documento explica **de principio a fin** cómo funciona actualmente el backend del proyecto, qué JSON reales se consumen de **Deltron** e **Ingram Micro**, cómo se normalizan y cruzan los productos, cómo se calcula el **Deal Score (0–100)**, qué ocurre exactamente cuando buscas o actualizas en vivo desde la web, cómo crece **PostgreSQL**, cómo diseñar el futuro **pipeline de recuperación de imágenes** y qué pasa si subes todo a **Render, Netlify, Vercel, Neon, Supabase o un VPS** en capas gratuitas.

---

## 1. Mapa General de la Arquitectura

El backend corre en **Python 3.13 + FastAPI + SQLAlchemy 2.0 + APScheduler** (`backend/app/main.py`) conectado a **PostgreSQL 16** (Docker en puerto `5433`).

```text
  [ Scheduler 08:00 / 16:00 Lima ]      [ Botón Manual / Web UI ]
                 \                                 /
                  v                               v
   ┌────────────────────────────────────────────────────────────┐
   │  1. Conectores (app/connectors/)                           │
   │     • DeltronClient: /api/catalogo (gzip), /precio, /stock │
   │     • IngramClient: OAuth2 + /catalog + P&A (lotes de 50)  │
   └─────────────────────────────┬──────────────────────────────┘
                                 │ list[NormalizedItem]
                                 v
   ┌────────────────────────────────────────────────────────────┐
   │  2. Pipeline de Ingesta (app/services/sync_service.py)     │
   │     a) Normaliza Marca + MPN -> MasterProduct              │
   │     b) Clasifica promo (Regex -> caché DB -> gpt-6-luna)   │
   │     c) Carga histórico 90d + precio competidor (en lote)   │
   │     d) Calcula effective_price + Deal Score (0-100)        │
   │     e) Actualiza DistributorListing + inserta PriceSnapshot│
   └─────────────────────────────┬──────────────────────────────┘
                                 │
                                 v
   ┌────────────────────────────────────────────────────────────┐
   │  3. Evaluador de Alertas (evaluate_alerts)                 │
   │     • Filtra según AlertRule + Cooldown (SentAlert)        │
   │     • Top candidatos -> OpenRouter (openai/gpt-6-luna)     │
   │     • Guarda en Bandeja Web + envía WhatsApp Cloud API     │
   └────────────────────────────────────────────────────────────┘
```

### ¿Por qué el diseño está optimizado para ~4,300 SKUs?
Deltron tiene **`3,307` SKUs** e Ingram Perú tiene **`982` SKUs físicos autorizados en stock** (~`4,300` en total). En vez de hacer miles de consultas SQL una por una dentro de un bucle (problema N+1), `ingest_items()` precarga en memoria en **4 consultas globales**:
1. Todos los `MasterProduct` existentes.
2. Todos los `DistributorListing` del distribuidor.
3. Todos los `PriceSnapshot` de los últimos 90 días.
4. Los precios mínimos de la competencia por `master_product_id` + la caché de promociones (`PromoClassificationCache`).

Gracias a eso, procesar e indexar **3,307 productos completos** en PostgreSQL tarda apenas unos **2–3 segundos**.

---

## 2. Qué JSON se leen exactamente y cómo se transforman

### A. Deltron Partner API v1.0.0 (`app/connectors/deltron.py`)

#### 1) Autenticación (`POST /api/auth/token`)
* **Entrada:** `{"api_key": "...", "api_secret": "..."}` desde tu `.env`.
* **Respuesta real:**
  ```json
  {
    "status": "ok",
    "result": {
      "token": "q7Vn2xKp...",
      "token_type": "Bearer",
      "expires_in": 86400,
      "expires_at": "2026-11-30T15:25:20-05:00",
      "client_ip": "179.6.164.145"
    }
  }
  ```
* **Qué hace el backend:** `DeltronClient.get_token()` guarda este token en PostgreSQL (`api_token_cache`) y también reutiliza `data/deltron_token.json` si aún tiene >120 segundos de vigencia. Así solo consume **1 de tus 50 llamadas diarias** permitidas a `/api/auth/token`.
* **Regla crítica de Deltron:** todas las consultas deben salir desde una de las **3 IPv4 públicas autorizadas** en el portal de Deltron; si cambia la IP, responde `HTTP 403`.

#### 2) Catálogo completo (`GET /api/catalogo`)
* **Cuota real de tu cuenta:** **8 por día** y **4 cada 4 horas**.
* **Tamaño real medido:** **`1.39 MB`** comprimido con gzip (`21.22 MB` JSON descomprimido), descarga en ~`2.9 s`.
* **Estructura real del JSON recibido (`26` campos por ítem):**
  ```json
  {
    "status": "ok",
    "result": {
      "total": 3307,
      "currency_cod": "USD",
      "currency_change_val": 3.48,
      "items": [
        {
          "sku": "NBLEN82YU00X6LM",
          "part_number": "82YU00X6LM",
          "mini_code": "502341",
          "name": "NB LEN V15 R5-7520U/8/256/FREE",
          "brand_name": "LENOVO - IDEA",
          "category_name": "NOTEBOOKS LAPTOPS PORTATILES",
          "subcategory_name": "...",
          "use_type_name": "Producto Final",
          "condition_name": "(NV) Nuevo",
          "price": 621.0,
          "price_promo": 430.5,
          "promo_label": "Precio referencial",
          "promociones": [
            {
              "promocion_id": "#PROMOCION...",
              "promocion_descripcion": "SUPER DELTRON DAYS $430.50 + IGV...",
              "precio": 430.5,
              "stock": { "almacenes": [...] }
            }
          ],
          "stock": {
            "almacenes": [
              {"almacen_id": "000", "almacen_name": "LIMA (PRINCIPAL)", "cantidad": 20, "hay_mas": true},
              {"almacen_id": "020", "almacen_name": "AREQUIPA", "cantidad": 20, "hay_mas": true}
            ]
          },
          "trans": [
            {"fecha_llegada_estimada": "2026-12-02 00:00:00", "disponible": 17, "hay_mas": false}
          ],
          "images": {
            "image_listado": "https://imagenes.deltron.com.pe/images/productos/items/blanco.jpg",
            "images_carrusel": []
          }
        }
      ]
    }
  }
  ```
* **Cómo lo normaliza `parse_deltron_catalog_payload()`:**
  * Moneda: **USD sin IGV** (`currency_change_val` se guarda en `latest_fx_rate_pen` para mostrar el estimado en Soles con 18% IGV en la web: `precio * fx_rate * 1.18`).
  * Almacenes (`parse_deltron_warehouses()`): agrupa los 13 códigos en 3 cubetas rápidas:
    * **Arequipa (`stock_arequipa`):** almacenes `020` (`AREQUIPA`) y `021` (`AREQUIPA - COMPUPLAZA`).
    * **Lima (`stock_lima`):** almacenes `000` (`LIMA PRINCIPAL`), `005` (`LIMA SURQUILLO`), `007` (`LIMA - COMPUPLAZA`).
    * **Otras provincias (`stock_other`):** Chiclayo (`010`), Trujillo (`011`), Piura (`013`), Cusco (`030`), Huancayo (`050`), Juliaca (`060`), Tarapoto (`070`), Tacna (`080`).
  * Promociones: concatena todas las `promocion_descripcion` del arreglo `promociones[]` en `promo_text`.

#### 3) Consulta en vivo de un solo SKU (`GET /api/precio?sku=...` + `GET /api/stock?sku=...`)
* **Cuota:** `60/hora` (`/precio`) y `120/hora` + `60/min` (`/stock`). **No gasta cuota de `/api/catalogo`**.
* **Estructura real descubierta en pruebas:** ambos endpoints envuelven el resultado dentro de `result.items[0]`:
  ```json
  // GET /api/precio?sku=NBLEN82YU00X6LM
  {"status": "ok", "result": {"total": 1, "items": [{"sku": "NBLEN82YU00X6LM", "price": 621.0, "price_promo": 430.5}]}}

  // GET /api/stock?sku=NBLEN82YU00X6LM
  {"status": "ok", "result": {"items": [{"sku": "NBLEN82YU00X6LM", "stock": {"almacenes": [...]}}]}}
  ```
* `DeltronClient.fetch_live_sku()` desempaqueta `result.items[0]` y `routes_sync.py` actualiza precios, stock y recalcula el **Deal Score** al instante.

---

### B. Ingram Micro Reseller API v6 (`app/connectors/ingram.py`)

Listo para activarse en cuanto Ingram apruebe tu app `402582-catalogmonitor`:
1. Obtiene token Bearer de 24 h vía `POST /oauth/oauth30/token` (`client_credentials`).
2. Envía cabeceras obligatorias de Perú en cada llamada: `IM-CustomerNumber: 402582`, `IM-CountryCode: PE`, `IM-CorrelationID`, `IM-SenderID`.
3. Pagina `GET /resellers/v6/catalog` (`pageSize=100`, ~10 páginas para tus ~982 productos físicos) para traer `ingramPartNumber`, `vendorPartNumber` (MPN), `upcCode`, `vendorName` y categoría.
4. Agrupa los SKUs en **lotes de máximo 50** y llama a `POST /resellers/v6/catalog/priceandavailability` con pausas de `1.05 s` entre lotes (respetando el límite de `60 llamadas/minuto`).
5. **Reconstrucción de descuento web (`ZWEB`):** en Ingram P&A, `customerPrice` ya viene descontado cuando hay promo web y `totalPromotionAmount` viene negativo (ej. `-0.29`). El conector reconstruye `price_regular = customerPrice - totalPromotionAmount` y asigna `price_promo = customerPrice` para poder comparar porcentajes igual que en Deltron.

---

## 3. Modelo de Datos en PostgreSQL (`app/db/models.py`)

El esquema combina tablas relacionales (estado actual ultrarrápido) con una tabla *append-only* de serie de tiempo (`price_snapshots`):

| Tabla | Qué guarda | Por qué existe |
|---|---|---|
| `distributors` | `deltron`, `ingram` | Catálogo de mayoristas configurados. |
| `master_products` | Producto canónico (`brand_normalized` + `mpn_normalized`, `ean_upc`) | Une el mismo producto físico entre Deltron e Ingram aunque tengan SKUs internos distintos. |
| `distributor_listings` | 1 fila por `(distributor_id, dist_sku)` + columnas `latest_*` | **Clave de rendimiento:** guarda la foto más reciente (`latest_deal_score`, `latest_effective_price`, `latest_stock_arequipa`, etc.) para que los filtros del dashboard respondan en **< 5 ms** sin recorrer el histórico completo. |
| `price_snapshots` | Historial cronológico (`listing_id`, `captured_at`, `price_regular`, `effective_price`, `stock_*`, `deal_score`) | Alimenta el gráfico SVG histórico y calcula la **mediana de 30 días** y el **mínimo de 90 días**. |
| `promo_classification_cache` | `text_hash` (SHA-256) → `promo_type`, `min_qty`, `classified_by` | Evita volver a clasificar o gastar tokens LLM en textos de promoción que ya vimos antes. |
| `sync_runs` | Auditoría de cada ejecución (`cron`, `manual`, `cache_import`) | Permite mostrar tu cuota usada (`0/8 hoy`, `0/4 en 4h`) y diagnosticar errores. |
| `alert_rules` y `sent_alerts` | Reglas de umbral + bandeja de alertas y registro de envíos WhatsApp | Impide spam mediante **cooldown** (ej. 72 h por SKU salvo que vuelva a bajar ≥ 2%). |
| `api_token_cache` | Tokens Bearer/OAuth2 + `expires_at` | Reutiliza tokens entre reinicios del servidor. |

---

## 4. Qué pasa paso a paso cuando el sistema procesa y busca

### Flujo 1: Emparejamiento entre Deltron e Ingram (`_resolve_master_product`)
1. Si viene **UPC/EAN** (Ingram lo trae en muchos productos), busca coincidencia exacta en `masters_by_upc`.
2. Si no, normaliza **Marca** + **MPN** (`normalize_brand` + `normalize_mpn` en `app/intelligence/categories.py`):
   * Deltron usa sub-marcas como `"LENOVO - IDEA"` o `"HP COMERCIAL"` mientras Ingram usa `"Lenovo"` o `"HP"`. `normalize_brand()` las unifica a `"LENOVO"` y `"HP"` (`"HP ENTERPRISE..."` → `"HPE"`).
   * `normalize_mpn()` quita espacios, guiones y barras (`"SNV3S/1000G"` → `"SNV3S1000G"`), **pero conserva sufijos con `#`** (`"D2TT9LA#ABM"` ≠ `"D2TT9LA#ABA"`) para no mezclar laptops con teclado en español (`#ABM`) e inglés (`#ABA`).
3. Si ambos distribuidores comparten `(brand_normalized, mpn_normalized)`, quedan ligados al mismo `MasterProduct` y comparan precios automáticamente.

### Flujo 2: Clasificación Híbrida de Promociones (`app/intelligence/promo_classifier.py`)
En la descarga real de Deltron descubrimos que **no todo `price_promo < price` es una oferta real por 1 unidad** (muchos exigen `3+2` o `Compra 20 impresoras`, y `13` ítems incluso tienen `price_promo >= price` por un regalo agregado). Por eso cada promoción pasa por este embudo:

1. **Caché (`PromoClassificationCache`):** genera un hash SHA-256 con la dirección del precio (`lower` vs `higher`) + el texto limpio. Si ya existe en BD, se resuelve en **0 ms y \$0**.
2. **Reglas Regex determinísticas (`classify_promo_rules`):**
   * `price_promo >= price_regular` → **`PRICE_HIGHER_GIFT`** (cuesta más o igual porque suma regalo).
   * Detecta `"Combo: ..."`, `"(1) X + (1) Y"` → **`BUNDLE_COMBO`** (`combo_required = True`).
   * Detecta `"3+2"`, `"7+1"` o `"Compra 20..."` / `"Por la compra de 5 uni..."` → **`VOLUME_TIER`** y extrae `min_qty` (ej. `3`, `7`, `20`, `5`).
   * Detecta `"GRATIS (...)"` con `price_promo < price_regular` → **`GIFT_INCLUDED`**.
   * Descuento directo sin trampa de volumen/combo → **`UNIT_DISCOUNT`** (`min_qty = 1`).
3. **Fallback LLM con OpenRouter (`openai/gpt-6-luna`):** solo si el texto es ambiguo y `OPENROUTER_API_KEY` está configurada, consulta a `openai/gpt-6-luna` en `response_format: json_object` (`temperature=0.0`) y **guarda el veredicto en PostgreSQL** para nunca volver a pagarlo.

### Flujo 3: Precio Efectivo Comparable (`compute_effective_price`)
* Si el ítem es `UNIT_DISCOUNT` o `GIFT_INCLUDED` (y `price_promo < price_regular`), su `effective_price` es `price_promo`.
* Si es `VOLUME_TIER`, `BUNDLE_COMBO` o `PRICE_HIGHER_GIFT`, su `effective_price` **sigue siendo `price_regular`** (para que un paquete de 20 impresoras no falsee el precio unitario ni la curva histórica).

### Flujo 4: Cómo se calcula exactamente el Puntaje `0–100` (`compute_deal_score` en `app/intelligence/scorer.py`)

El algoritmo suma 5 bloques transparentes (guardados en `score_breakdown`) y limita a `<= 20` si no hay stock total (`stock_total <= 0`):

1. **Descuento y Caída Histórica (0 a 45 pts):**
   * Calcula el % de descuento de la promo (`promo_drop_pct`) y el % de caída frente a la mediana móvil de 30 días (`hist_drop_pct`). Toma el mayor (`best_drop_pct`).
   * Si es `VOLUME_TIER` con `min_qty > 5`, multiplica `best_drop_pct * 0.25` (penalización fuerte para que compras de 20 unidades no lideren el ranking). Si es `BUNDLE_COMBO`, `* 0.35`.
   * Puntos base: `min(25, best_drop_pct * 0.9)`.
   * Bono mínimo histórico: **`+10 pts`** si hay al menos 3 snapshots previos y `effective_price < min_90d`.
   * Bono por magnitud: **`+10 pts`** si `best_drop_pct >= 25%` (escalado lineal entre `12%` y `24%`).
2. **Arbitraje Cruzado Deltron vs Ingram (0 a 20 pts):**
   * Si el mismo `MasterProduct` tiene stock en la competencia, calcula `%` más barato vs competidor (`min(20, arbitrage_pct)`).
3. **Pureza de la Promoción (0 a 15 pts):**
   * `UNIT_DISCOUNT`: **`+15`**
   * `GIFT_INCLUDED`: **`+10`**
   * `VOLUME_TIER`: **`+5`** si `min_qty <= 5`, **`0`** si exige > 5 unidades.
   * `BUNDLE_COMBO`: **`+4`**
   * Sin promo marcada pero bajó `>= 10%` frente a su mediana histórica: **`+12`** (detecta bajadas silenciosas de precio base!).
4. **Logística / Almacén Preferido (0 a 15 pts):**
   * Stock en **Arequipa (`020`/`021`) > 0**: **`+15 pts`** (`logistics_hub = "Arequipa"`).
   * Sin stock en Arequipa pero stock en **Lima (`000`/`005`/`007` o `PE10`) > 0**: **`+12 pts`** (`"Lima"`).
   * Solo en otras provincias (`stock_other > 0`): **`+4 pts`** (`"Provincia"` — sigue visible en la web por si aparece una ganga extrema que compense el courier).
   * Sin stock: **`0 pts`**.
5. **Nivel de Categoría (0 a 5 pts):**
   * `core` (Laptops, PCs, GPUs, CPUs, SSDs, RAM, Motherboards, Monitores, Redes, Servidores): **`+5`**
   * `extended` (UPS, Impresoras, Tablets, Audio, Periféricos, TV, Consolas): **`+3`**
   * `software` (Licencias, Microsoft): **`+1`**
   * `accessories_other` (Repuestos, Suministros, Misceláneos): **`0`**

> **Ejemplo real medido hoy (`NBLEN82YU00X6LM` — Lenovo V15 R5):**
> Base `$621.00` → Promo `$430.50` (`-30.7%`, `UNIT_DISCOUNT`, AQP `20`, `core`):
> `25.0` (descuento) + `10.0` (magnitud `>=25%`) + `0` (sin histórico de 3 días ni Ingram aún) + `15.0` (`UNIT_DISCOUNT`) + `15.0` (stock Arequipa) + `5.0` (`core`) = **`70 / 100`**.
> Cuando acumule 3+ días de histórico y conecte Ingram, los top deals podrán subir hasta `90–100`.

### Flujo 5: Qué sucede cuando buscas o filtras en la Web (`/api/deals` y `/api/catalog`)
1. El frontend Next.js hace `GET /api/deals?min_score=30&hub=arequipa&unit_only=true...` hacia el puerto `3000`.
2. `next.config.ts` reescribe `/api/*` internamente hacia FastAPI (`http://127.0.0.1:8001/api/*`), evitando problemas de CORS y simplificando la PWA.
3. FastAPI consulta directamente `distributor_listings` usando índices (`ix_listing_deal_score`, `ix_listing_category_tier`, `ix_listing_part_number`), filtra con `ILIKE` sobre `title`, `dist_sku`, `part_number` y `brand_raw`, ordena por `latest_deal_score DESC, latest_stock_arequipa DESC`, y adjunta cualquier par competidor con el mismo `master_product_id`.
4. Al hacer clic en una tarjeta, `GET /api/catalog/{id}` devuelve los hasta `180` snapshots de `price_snapshots` para pintar la gráfica histórica y los cruces entre distribuidores.

### Flujo 6: Evaluación de Alertas, Analista LLM y WhatsApp (`evaluate_alerts`)
1. Toma las reglas activas (`AlertRule`, por defecto `min_deal_score >= 65`, `unit_deals_only = True`, `allowed_tiers = [core, extended, software]`, `cooldown_hours = 72`).
2. Excluye productos ya alertados dentro de la ventana de `cooldown_hours`, **a menos que su precio efectivo haya vuelto a bajar otro `>= 2%`** (`effective_price < recent.effective_price * 0.98`).
3. Toma los top 15 candidatos que pasaron las reglas matemáticas y, si `OPENROUTER_API_KEY` está configurada, llama una sola vez a **`openai/gpt-6-luna`** (`analyze_top_deals_with_llm`) para que descarte falsos positivos y agregue una nota ejecutiva en español.
4. Formatea el mensaje (`format_deal_whatsapp_message`), lo guarda en `sent_alerts` (para la bandeja in-app) y lo envía por Meta WhatsApp Cloud API (o queda como `skipped_unconfigured` en vista previa si faltan las claves de WhatsApp).

---

## 5. Crecimiento Real de PostgreSQL y Pipeline de Imágenes

### A. ¿Cuánto pesa PostgreSQL realmente? (Medido hoy en Docker)
Tras ingerir los **3,307 productos reales de Deltron**, la base de datos completa pesa apenas **`14 MB`**:
* `distributor_listings`: **`3.58 MB`** (prácticamente fijo).
* `price_snapshots` (1 captura de 3,307 SKUs): **`1.41 MB`**.
* `master_products`: **`1.18 MB`**.

**Proyección con Deltron + Ingram (~4,300 SKUs):**
* **2 snapshots diarios (08:00 y 16:00):** `~3.6 MB/día` → `~110 MB/mes` → **`~1.3 GB/año`**.
* **Optimización recomendada a futuro (Delta-Snapshots):** guardar fila nueva en `price_snapshots` **solo si cambió el precio, promo o stock** (más 1 fila semanal de control). Eso reduce el crecimiento a **`~250–350 MB/año`**, entrando cómodo en planes gratuitos de **500 MB – 1 GB**.

### B. El problema real de las imágenes y cómo hacer un Pipeline de Recuperación
Al inspeccionar hoy los `3,307` ítems del JSON real de Deltron (`images.image_listado`) descubrimos un dato clave:
* **`1,164 / 3,307` (`35.2%`)** tienen foto real en `imagenes.deltron.com.pe`.
* **`2,143 / 3,307` (`64.8%`)** traen **`.../items/blanco.jpg`** (imagen en blanco de relleno).

Si quieres que la UI se vea profesional y sin cuadros blancos:
1. **Regla 1 (No guardar binarios dentro de PostgreSQL):** guarda solo la **URL pública** en `master_products.image_url` / `distributor_listings.image_url`.
2. **Regla 2 (Detectar placeholders):** marca como "sin foto" cualquier URL terminada en `blanco.jpg` (Deltron) o nula.
3. **Pipeline en cascada (solo corre 1 vez por cada SKU nuevo sin foto):**
   ```text
   SKU nuevo sin foto real (no blanco.jpg)
     ├─► 1. ¿Tiene match en Ingram por MPN/UPC con imagen (pimcontent1 / inquirecontent2)? -> usar esa
     ├─► 2. Buscar imagen oficial del fabricante por Brand + MPN (o feed/API tipo Icecat Open)
     └─► 3. Subir/cachear copia optimizada (WebP/JPG ~30-60 KB) a Object Storage (Cloudflare R2)
            y guardar la URL del CDN en master_products.image_url
   ```
* **Tamaño total si cacheas imágenes de los ~4,300 SKUs:** ~`4,300` fotos × `50 KB` ≈ **`215 MB`** en total (prácticamente nada frente a los **10 GB gratis** de Cloudflare R2).
* *(Nota legal de términos de uso de Deltron: sus imágenes solo pueden usarse para presentar/comercializar productos de Deltron en tus canales comerciales, nunca revenderlas como base de datos a terceros).*

---

## 6. ¿Conviene subirlo a Render, Netlify u otro SaaS gratis? (Análisis honesto a baja escala)

Aunque el tráfico de usuarios será mínimo (1 persona o un equipo pequeño), **este proyecto tiene 3 requisitos técnicos especiales** donde los planes gratuitos tradicionales chocan:

1. **Whitelist estricta de IPv4 fija en Deltron:** Deltron rechaza con `403` cualquier llamada desde IPs no registradas (máx. 3 IPs).
2. **Cron automático en segundo plano (08:00 y 16:00):** un backend que "se duerme" por inactividad **no ejecuta `APScheduler`** a las 8:00 AM.
3. **Persistencia de PostgreSQL:** el histórico de precios es el activo principal del sistema; no sirve una BD gratuita que caduque al mes.

### Comparativa real de plataformas gratuitas / bajo costo

| Servicio | Qué soporta gratis | Limitaciones críticas para ESTE proyecto | Veredicto |
|---|---|---|---|
| **Render (Free)** | 750 h/mes Web Service (512 MB RAM); Postgres Free (1 GB). | **1)** El Web Service **se duerme tras 15 min sin tráfico** (mata el cron interno y demora ~50 s en despertar).<br>**2)** Las IPs de salida gratuitas **son compartidas** (IPs dedicadas requieren Workspace Pro pago).<br>**3)** **PostgreSQL Free expira y se borra a los 30 días** (+14 días de gracia). | **No recomendado** para backend/BD gratis por expiración de BD a los 30 días y falta de IP fija exclusiva. |
| **Netlify (Free)** | 300 créditos/mes (~15 GB bandwidth si todo va a tráfico, ~20 deploys/mes). | Solo sirve para **frontend / funciones cortas**; no tiene BD ni cron persistente ni IP fija para `/api/catalogo` (timeout). | **Solo útil para el Frontend**, pero Vercel Hobby es más generoso para Next.js. |
| **Vercel (Hobby Free)** | 100 GB transferencia/mes, soporte nativo completo de Next.js 15 App Router. | Mismo tema: ideal para Frontend; el backend Python + IP fija debe vivir aparte. | **Excelente para alojar el Frontend Next.js gratis.** |
| **Neon (Free Postgres)** | **1 GB** almacenamiento por proyecto, 100 CU-h/mes, 5 GB egress. **No expira a los 30 días.** | Con delta-snapshots (~300 MB/año), 1 GB te dura **2–3 años** sin pagar \$0. | **Mejor PostgreSQL serverless gratis** si separas la BD. |
| **Supabase (Free)** | **500 MB** Postgres, 1 GB storage, 5 GB egress. | **Se pausa tras 7 días de inactividad** (no pasa si el cron escribe diario) y el límite de 500 MB es más ajustado que Neon (1 GB). | Viable con delta-snapshots, pero Neon da el doble de espacio (1 GB). |
| **Cloudflare R2 (Free)** | **10 GB/mes** almacenamiento + **egress (ancho de banda) GRATIS e ilimitado**. | Pide tarjeta para habilitar cuenta (no cobra si estás dentro de 10 GB y 10M lecturas/mes). | **Imbatible para guardar las imágenes cacheadas.** |

### Las 2 mejores arquitecturas recomendadas para desplegarlo

#### Opción A — La más simple, estable y sin sorpresas (`~$4–6 USD/mes`, 100% todo incluido)
* **Un VPS básico (Hetzner, DigitalOcean, Vultr, Lightsail)** o **Oracle Cloud Always Free** (si te aprueba cuenta):
  * Corre todo con **Docker Compose** (PostgreSQL + Backend FastAPI/APScheduler + Frontend Next.js + Nginx HTTPS).
  * Tiene **IPv4 pública fija exclusiva** → la registras 1 sola vez en Deltron y nunca vuelve a dar `403`.
  * **Nunca se duerme** → el cron de 08:00 y 16:00 + futuros **Webhooks de Ingram `StockUpdate` cada 15 min** funcionan 24/7 sin límites artificiales de créditos ni BD que caduque.
  * Con ~4,300 SKUs, un VPS de **1–2 GB RAM** va sobrado.

#### Opción B — Arquitectura híbrida "Todo Gratis" (si quieres \$0 absoluto por ahora)
* **Frontend:** **Vercel (Hobby Free)** conectado a GitHub (despliegues automáticos, 100 GB/mes).
* **Base de datos:** **Neon Free Postgres** (1 GB gratis sin expiración a los 30 días, activando delta-snapshots).
* **Imágenes:** **Cloudflare R2** (10 GB gratis, 0 costo de transferencia).
* **Backend + Cron:** **Oracle Cloud Always Free** (VPS con IPv4 fija gratuita) **o** correr solo el worker de sincronización en un PC/mini-PC local / GitHub Actions? *(Ojo: GitHub Actions tampoco tiene IP fija para Deltron, por eso para Deltron **siempre** conviene una IPv4 fija en VPS o tu PC/oficina registrada en las 3 IPs de Deltron).*
