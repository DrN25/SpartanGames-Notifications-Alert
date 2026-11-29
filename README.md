# Argos Deal Hunter (`Notifications_Alert`)

Monitor diario de precios, histórico de tendencias, puntaje **0–100**, cruce por **MPN** entre **Deltron** e **Ingram Micro Perú**, clasificación de promociones con **OpenRouter (`openai/gpt-6-luna`)**, dashboard **Next.js (Web + PWA)** y alertas por **WhatsApp Cloud API**.

## Arquitectura

- **PostgreSQL 16 (Docker, puerto `5433`):** catálogo canónico (`master_products`), listings por distribuidor, snapshots diarios de precio/stock, caché de clasificación de promos (`promo_classification_cache`) e historial de alertas/cooldown.
- **Backend (`backend/`, Python + FastAPI + APScheduler):**
  - Conector **Deltron Partner API v1.0.0** (token 24 h cacheado, gzip `/api/catalogo`, control de cuota 8/día y 4/4h, y consulta en vivo por SKU `/api/precio` + `/api/stock`).
  - Conector **Ingram Micro Reseller API v6 (PE)** (OAuth2, búsqueda paginada + lotes de 50 SKUs para P&A).
  - **Deal Score (0–100):** descuento/caída histórica (45) + arbitraje entre distribuidores (20) + pureza de promo unitaria vs volumen/combo (15) + logística Arequipa/Lima (15) + tier de categoría (5).
  - **Clasificador + Analista LLM:** reglas determinísticas rápidas + OpenRouter (`openai/gpt-6-luna`) cacheado por hash.
- **Frontend (`frontend/`, Next.js + Tailwind + PWA):**
  - `/` **Oportunidades del Día** (filtros por Arequipa/Lima/Todo Perú, puntaje mínimo, solo ofertas unitarias, categorías y actualización manual).
  - `/catalog` **Catálogo & Histórico** (62 categorías, gráfica de histórico y comparación cruzada MPN).
  - `/alerts` **Alertas, Reglas & WhatsApp** (bandeja in-app, reglas editables y prueba de envío WhatsApp).

## Inicio rápido

1. **Levantar PostgreSQL:**
   ```powershell
   docker compose up -d
   ```
2. **Backend (puerto `8001`):**
   ```powershell
   .\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --port 8001
   ```
3. **Frontend (puerto `3000`):**
   ```powershell
   cd frontend
   npm run dev
   ```
4. **Tests del backend:**
   ```powershell
   .\.venv\Scripts\pytest.exe backend/tests -v
   ```
