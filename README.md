# 📈 Omni-Channel E-Commerce Price & Sentiment Tracker

*Hệ thống tự động thu thập & phân tích biến động giá và cảm xúc đánh giá trên Shopee · Lazada · TikTok Shop*

![Python](https://img.shields.io/badge/python-3.11+-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-async-009688) ![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-ff4b4b) ![Docker](https://img.shields.io/badge/docker--compose-1%20command-2496ed)

---

## 1. Overview / Tổng quan

**EN.** Sellers lose margin when a competitor silently undercuts them, and miss product problems buried in thousands of reviews. This project continuously (1) crawls price / sold-count / review data from several marketplaces, (2) stores a time series of every listing, (3) analyses Vietnamese customer reviews (teencode and unaccented text included) into sentiment and "top praised / top complained" keywords, and (4) raises price alerts when a listing falls below your **target price** or drops **≥ 15 %** versus its recent median. Everything is exposed through a REST API (Swagger) and an interactive dashboard.

**VI.** Người bán dễ mất lợi nhuận khi đối thủ hạ giá mà không biết, và bỏ sót lỗi sản phẩm nằm trong hàng nghìn bình luận. Hệ thống này tự động: (1) thu thập giá / lượt bán / bình luận từ nhiều sàn, (2) lưu chuỗi thời gian từng listing, (3) phân tích cảm xúc bình luận tiếng Việt (có teencode, không dấu) và trích từ khóa khen/chê, (4) cảnh báo khi giá thấp hơn **giá mục tiêu** hoặc **giảm ≥ 15 %** so với trung vị gần đây — hiển thị qua REST API (Swagger) và dashboard tương tác.

> **Demo-safe by design.** Real marketplaces block bots, so the repo ships a **Mock Storefront** (a fake marketplace served over real HTTP) that generates 30 days of realistic price moves, flash sales, sales volume and Vietnamese reviews. The crawler talks to it exactly as it would to a real site; swapping in real URLs needs no crawler changes.
> *Các sàn thật thường chặn bot nên dự án kèm **Mock Storefront** (sàn giả lập qua HTTP thật). Crawler gọi nó y hệt sàn thật — chỉ cần đổi URL.*

### Features
- **Async crawler** (`asyncio` + `httpx`): bounded concurrency, User-Agent rotation, proxy round-robin, jittered pacing, exponential backoff, `Retry-After`, bot-challenge detection, per-target failure isolation; optional Playwright fallback.
- **Hybrid Vietnamese sentiment**: explainable lexicon (negation, intensifiers, teencode, no-accent) **+** TF-IDF / Logistic Regression (scikit-learn) trained from star ratings — light, offline, no GPU.
- **Keyword mining**: top praised / complained phrases per product ("đóng gói kỹ", "giao chậm", "kính xước"…).
- **Price alerts**: below-target and sharp-drop rules, severity levels, competitor flag.
- **APScheduler** periodic scans + manual **Trigger Scan** endpoint.
- **Streamlit dashboard**: cross-platform price lines, sentiment pie/bar, keyword cloud + tables, red-highlighted alert table.
- **One-command deploy**: `docker compose up -d`.

---

## 2. Architecture / Kiến trúc

```mermaid
flowchart LR
    subgraph SRC["Data sources / Nguồn dữ liệu"]
        MOCK["Mock Storefront<br/>/mock/items (FastAPI router)"]
        REAL["Real marketplaces<br/>Shopee · Lazada · TikTok Shop"]
    end

    subgraph SCAN["Scan pipeline / Luồng quét"]
        SCH["Scheduler<br/>APScheduler (interval)"]
        CR["Async Crawler<br/>httpx · UA rotation · retry + backoff"]
        PA["Parsers<br/>payload → typed snapshots"]
        AN["Analyzer<br/>lexicon + scikit-learn"]
    end

    DB[("SQLite / PostgreSQL<br/>SQLAlchemy ORM")]
    API["REST API<br/>FastAPI + Swagger /docs"]
    DASH["Dashboard<br/>Streamlit + Plotly"]
    USER(("User"))

    SCH -- "every N min" --> CR
    API -- "POST /scan" --> CR
    CR -- "GET item / reviews" --> MOCK
    CR -. "plug-in URLs" .-> REAL
    CR --> PA --> DB
    DB --> AN -- "label + score" --> DB
    DB --> API
    API --> DASH
    USER --> DASH
    USER --> API
```

**One scan, step by step**

```mermaid
sequenceDiagram
    participant S as Scheduler / POST /scan
    participant C as Crawler
    participant M as Marketplace (mock or real)
    participant D as Database
    participant A as Analyzer
    S->>D: load tracked listings
    S->>C: crawl(targets)
    par up to N concurrent listings
        C->>M: GET item (random UA, maybe via proxy)
        M-->>C: 429 / 503
        C->>C: exponential backoff + jitter
        C->>M: retry GET item
        M-->>C: 200 price, sold, rating
        C->>M: GET reviews pages
    end
    C->>D: append PriceHistory, upsert listing, insert new reviews (deduplicated)
    D->>A: unscored reviews
    A->>D: SentimentLabel + SentimentScore
    D-->>S: ScanReport (ok / failed / new points / alerts)
```

| Module | Responsibility |
|---|---|
| `scraper/` | Mock engine & storefront, fetchers (httpx / Playwright / in-process), retry, parsers, crawler, scan pipeline |
| `analyzer/` | Text normalisation, lexicon, hybrid sentiment, keyword extraction, price-alert rules |
| `database/` | ORM models, session, seed, read queries |
| `api/` | FastAPI routes & schemas |
| `dashboard/` | Streamlit UI (talks to the API only) |
| `scheduler.py`, `bootstrap.py` | Periodic worker; idempotent setup (tables → 30-day seed → train → score) |

---

## 3. Database design (ERD) / Thiết kế CSDL

```mermaid
erDiagram
    PRODUCTS ||--o{ LISTINGS : "is sold as"
    LISTINGS ||--o{ PRICE_HISTORIES : "records"
    LISTINGS ||--o{ REVIEWS : "receives"

    PRODUCTS {
        int id PK
        string name
        string sku UK
        string category
        int target_price "VND, alert threshold"
        datetime created_at
    }
    LISTINGS {
        int id PK
        int product_id FK
        string platform "Shopee | Lazada | TikTok Shop"
        string seller_name
        string url UK
        int current_price
        int original_price
        int sold_count
        float rating_avg
        datetime updated_at
    }
    PRICE_HISTORIES {
        int id PK
        int listing_id FK
        int price
        int sold_count
        datetime recorded_at "UK with listing_id"
    }
    REVIEWS {
        int id PK
        int listing_id FK
        string reviewer_name
        int rating "1-5"
        text comment
        string sentiment_label "Positive | Neutral | Negative, nullable"
        float sentiment_score "-1..1, nullable"
        datetime created_at
    }
```

Prices are integer VND; timestamps are naive UTC. Deleting a product cascades to its listings, history and reviews.

---

## 4. Quick start / Chạy nhanh

### Docker (recommended / khuyến nghị)

```bash
cp .env.example .env            # optional
docker compose up -d --build
```

| Service | URL |
|---|---|
| Swagger UI | http://localhost:8000/docs |
| Dashboard | http://localhost:8501 |

On first boot the API creates the tables, seeds 6 products × 6 listings × 30 days of history, trains the sentiment model and scores all reviews (~10–40 s; the dashboard waits for the API healthcheck). The `scheduler` container then scans every `SCAN_INTERVAL_MINUTES` (default 15). PostgreSQL instead of SQLite:

```bash
docker compose -f docker-compose.yml -f docker-compose.postgres.yml up -d --build
```

### Local (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

uvicorn api.main:app --port 8000          # terminal 1: API + mock storefront (auto bootstrap)
python -m scheduler                       # terminal 2: periodic scans
streamlit run dashboard/app.py            # terminal 3: dashboard

python -m scraper.pipeline --once --inprocess   # one scan, no network, no server needed
python bootstrap.py --reset                     # rebuild DB from scratch
```

### Smoke test the running stack

```bash
python scripts/smoke_test.py            # defaults to http://localhost:8000
```

Checks health, seeded data, 3-platform history, sentiment scoring, keywords, alerts, then triggers a scan and waits for the report.

### Try the API

```bash
curl -X POST localhost:8000/scan                       # Trigger Scan (202, runs in background)
curl localhost:8000/scan/status
curl "localhost:8000/products/1/price-history?days=30"
curl "localhost:8000/alerts?only_competitors=true"
```

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/products` | Track a product (+ optional listings) |
| GET | `/products`, `/products/{id}`, `/products/{id}/listings` | Browse tracked products |
| DELETE | `/products/{id}` | Stop tracking (cascade) |
| GET | `/products/{id}/price-history?days=&platform=` | Price series per listing |
| GET | `/products/{id}/sentiment` · `/keywords` · `/reviews` | Review analytics |
| GET | `/alerts?only_competitors=&drop_threshold=` | Price-drop alerts |
| POST | `/scan` · GET `/scan/status` | Manual scan + status |
| GET | `/mock/items/...` | Mock marketplace (demo mode) |

---

## 5. Async processing & anti-blocking / Xử lý bất đồng bộ & chống chặn

**Async model.** One scan = one `asyncio.gather` over all listings, throttled by an `asyncio.Semaphore` (`CRAWLER_CONCURRENCY`, default 8). Network I/O is non-blocking; the blocking SQLAlchemy work runs in `asyncio.to_thread` so the API event loop stays responsive while a scan runs. APScheduler runs with `max_instances=1, coalesce=True`, so scans never overlap.

**Anti-block toolkit** (`scraper/fetchers.py`, `scraper/retry.py`):

| Mechanism | How |
|---|---|
| UA / header rotation | Random realistic desktop + mobile UA, `Accept-Language: vi-VN` per request |
| Exponential backoff + jitter | `delay = step/2 + rand·step/2`, `step = min(cap, 0.5·2^attempt)` — avoids synchronized retry storms |
| `Retry-After` | Honoured (capped) on 429/503 |
| Retryable vs permanent | 408/425/429/5xx, timeouts, transport errors and **HTML challenge pages served with 200** are retried; 404 is not |
| Proxy rotation | `PROXY_URLS=p1,p2,…` → round-robin `httpx` clients |
| Human-like pacing | Optional random pre-request delay |
| Failure isolation | A dead listing is reported in `ScanReport.errors`; the rest of the scan continues |
| Browser fallback | `PlaywrightFetcher` for JS-rendered pages (`requirements-playwright.txt`) |
| Chaos testing | Mock storefront injects random 429/503 (`MOCK_FAILURE_RATE`) so retry is exercised constantly |

> ⚖️ **Responsible scraping.** Before pointing the crawler at a real marketplace, review its Terms of Service and robots.txt, prefer official/affiliate APIs where available, keep request rates low, and don't collect personal data. The mock mode exists so you never *need* to hit a live site to demo or develop.

---

## 6. Sentiment & keyword analysis

1. **Normalise**: lowercase → strip accents → expand teencode (`ko→không`, `đc→được`, `sp→sản phẩm`, `mn→mọi người`…), so "không xước" and "khong xuoc" are identical.
2. **Lexicon** (~100 phrases, longest-match-first): `không xước` is *positive* as a phrase, while `kính xước` is negative; a preceding `không/chẳng/chưa` flips polarity; `rất/cực/siêu/…quá` amplify. Score is squashed to `[-1, 1]` (`x/√(x²+1.5)`).
3. **Model**: TF-IDF (1–3-gram) + class-balanced Logistic Regression, trained on **star ratings of the stored reviews using text-only features** (distant supervision; no hand labelling). It is persisted to `MODEL_PATH` and retrained on bootstrap.
4. **Blend**: `0.6·lexicon + 0.4·model`; if the lexicon finds nothing, the model decides alone. Label: `≥ 0.25` Positive, `≤ -0.25` Negative, else Neutral.
5. **Keywords**: matched aspect phrases are counted once per review and split into praise / complaints.

> **Honest evaluation note.** On the bundled *synthetic* reviews the lexicon scores ≈ 99–100 % and the hybrid ≈ 100 % (they are template-generated, so this only proves the plumbing and the handling of teencode / unaccented / negation). Expect lower accuracy on real reviews: extend `analyzer/lexicon.py` with the vocabulary of your category and retrain on real data. The `HybridSentimentAnalyzer` interface also lets you drop in a transformer (e.g. PhoBERT) later.

---

## 7. Price-alert rules

For each listing, the latest price is compared with the **median of its previous 7 days**:

- `below_target` — latest price `<` product `TargetPrice`
- `sharp_drop` — drop `≥ ALERT_DROP_THRESHOLD` (default 15 %) vs the median
- Severity `critical` = both rules, or drop ≥ 25 %; otherwise `warning`
- `is_competitor` = seller ≠ `OWN_SELLER_NAME`; the dashboard paints competitor alerts red.

---

## 8. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/tracker.db` | SQLAlchemy URL (PostgreSQL supported) |
| `MOCK_BASE_URL` | `http://localhost:8000` | Base URL baked into seeded listing URLs |
| `ENABLE_MOCK_STOREFRONT` | `1` | Mount `/mock/*` inside the API |
| `MOCK_FAILURE_RATE` | `0.15` | Random 429/503 rate of the mock |
| `MOCK_SEED` / `HISTORY_DAYS` | `42` / `30` | Reproducible mock data |
| `SCAN_INTERVAL_MINUTES` | `15` | Scheduler period |
| `SCAN_MODE` | `http` | `inprocess` = scheduler without network |
| `CRAWLER_CONCURRENCY` | `8` | Max concurrent listings |
| `PROXY_URLS` | – | Comma-separated proxies |
| `ALERT_DROP_THRESHOLD` | `0.15` | Sharp-drop trigger |
| `OWN_SELLER_NAME` | `HCKT Official` | Your shop (everyone else = competitor) |
| `MODEL_PATH` | `./data/sentiment_model.pkl` | Trained model file (pickle — only load files you produced) |
| `API_URL` | `http://localhost:8000` | Used by the dashboard |

---

## 9. Plugging in a real marketplace

1. Add the product via `POST /products` with real listing URLs.
2. Write a parser that turns that site's JSON/HTML into `ItemSnapshot` / `ReviewSnapshot` (`scraper/parsers.py`) and choose `HttpxFetcher` or `PlaywrightFetcher`.
3. Set `ENABLE_MOCK_STOREFRONT=0`. Crawler, persistence, analyzer, alerts, API and dashboard stay unchanged.

---

## 10. Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

| File | Covers | Needs |
|---|---|---|
| `test_mock_engine.py` | determinism, price/sold invariants, flash sales, review realism | stdlib |
| `test_retry.py` | backoff maths, retry/give-up, non-retryable errors | stdlib |
| `test_crawler.py` | parsers, concurrency cap, failure isolation, flaky-source recovery | stdlib |
| `test_analyzer.py` | normalisation, negation, lexicon accuracy, model train/save/load, keywords, alert rules | scikit-learn |
| `test_database_seed.py`, `test_pipeline_db.py` | seed, cascade, full scan → persist → score → alerts | SQLAlchemy |
| `test_api.py` | every endpoint incl. mock storefront | FastAPI + httpx |

Tests needing an optional library skip themselves if it is missing. CI: `.github/workflows/ci.yml`.

---

## 11. Project structure

```
price_tracker/
├── api/            main.py · routes.py · schemas.py
├── analyzer/       text_utils · lexicon · sentiment · keywords · price_alerts · pipeline
├── scraper/        mock_engine · mock_storefront · fetchers · retry · user_agents · parsers · crawler · pipeline
├── database/       enums · models · session · seed · queries
├── dashboard/      app.py
├── tests/
├── bootstrap.py    scheduler.py    config.py
├── Dockerfile · docker-compose.yml · docker-compose.postgres.yml
└── requirements*.txt · .env.example · pytest.ini
```

## 12. Limitations & roadmap

- SQLite is ideal for the demo; use PostgreSQL for multiple writers at scale (compose override included).
- Alerts are computed on read (no notification channel yet) — next: email / Telegram / Zalo webhooks and an `Alerts` table with acknowledgement.
- Add Alembic migrations, authentication on write endpoints, and a labelled real-review dataset to benchmark the sentiment model (optionally PhoBERT).

## Architecture Overview

- `scraper/` & `scheduler.py`: Automated price scraping pipelines (with Playwright support).
- `analyzer/` & `database/`: Price history storage and trend/drop analysis.
- `api/` & `dashboard/`: Backend API and visualization dashboard.
- `tests/`: Automated pytest test suite (`pytest.ini`, `conftest.py`).

## Local Setup & Verification

```bash
python -m venv .venv
pip install -r requirements.txt -r requirements-dev.txt
pytest
docker-compose up -d --build
```
