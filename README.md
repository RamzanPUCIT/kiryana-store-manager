# Kiryana Store Manager

**FlyRank Backend AI Engineering · Capstone "Your 10x Solution" · Muhammad Ramzan**

A small backend for a Pakistani neighbourhood grocery shop (*kiryana*), built around my family's store, Shahbaz General & Grocery Store (شہباز کریانہ سٹور). It replaces the stock register, the *udhaar* (credit) notebook and the end-of-day hand count with one API:

- **Stock**: products with Urdu names, prices in rupees, and a minimum-stock alert.
- **Sales**: one transaction updates stock and the bill, and refuses to oversell. Each sale gets a **bilingual receipt PDF** with Urdu Nastaliq text.
- **Udhaar khata**: credit sales and payments per customer, with a live balance.
- **Nightly PDF report**: sales, cash vs udhaar, top items, a restock list and who owes what. A cron job builds it every night at 22:00 shop time, and it is cached.
- **AI order entry**: paste a list like *"2 kilo cheeni, ek chai ki patti, do sabun"* and get a priced draft bill from your own catalogue.

The problem, the 10x claim and the design are in [My 10x Solution - Muhammad Ramzan.md](My%2010x%20Solution%20-%20Muhammad%20Ramzan.md).

| Receipt (A5, Urdu + English) | Daily report (A4) |
| --- | --- |
| ![receipt](docs/receipt.png) | ![daily report](docs/daily-report.png) |

## Run it (two commands)

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # set JWT_SECRET and OWNER_PASSWORD
```

```bash
python seed.py                         # 1) demo data: 12 products, 3 customers, 2 days of sales
uvicorn app.main:app --reload          # 2) API on http://127.0.0.1:8000 — Swagger UI at /docs
```

PDFs use WeasyPrint. On Windows or macOS, follow its install note for the Pango library. On Ubuntu, run `sudo apt install libpango-1.0-0 libpangoft2-1.0-0`.

AI order entry needs an OpenAI-compatible key in `.env` (`OPENAI_API_KEY`, free from Groq). Without one, set `LLM_MODE=mock` to use a simple offline parser.

## 5-minute demo path

1. Open <http://127.0.0.1:8000/docs>, run **POST /auth/login** with `owner` and your `OWNER_PASSWORD`, click **Authorize** and paste the token.
2. **POST /ai/parse-order** with `{"text": "2 kilo cheeni, ek chai ki patti, do sabun aur 1 kg daal"}`. You get priced lines from the catalogue plus anything it couldn't match.
3. **POST /sales** with those `product_id` and `qty` values, `"payment": "udhaar"` and `"customer_id": 1`. You get 201 and a `receipt_url`.
4. **GET /sales/{id}/receipt** returns the receipt PDF.
5. **GET /customers/1/khata** shows the balance went up. **POST /customers/1/payments** with `{"amount": 500}` brings it down.
6. **POST /sales** with `{"items":[{"product_id":8,"qty":99}]}` returns **409**: there are only 3 milk packs.
7. **GET /reports/daily** returns today's PDF with `X-Cache: MISS`. Call it again for `HIT`, then make a sale and it is `MISS` again.

Or run the whole path at once against a running server: `OWNER_PASSWORD=... bash scripts/demo.sh`.

## The program concepts (7 of 7, no swaps)

| # | Concept | Where it lives |
| --- | --- | --- |
| 1 | **API endpoints**: status codes and validation | `app/shop.py`, `app/sales.py`. 201 create, 204 delete, 400 bad input (also from `errors.py` for any body error), 401, 404, **409 oversell** |
| 2 | **Database**: survives a restart | SQLite (`app/schema.sql`, `app/db.py`). The sale is one `BEGIN IMMEDIATE` transaction, so stock, bill and khata change together or not at all |
| 3 | **Authentication**: protected routes | `app/auth.py`. bcrypt-hashed owner password, 12-hour JWT, one `current_user` dependency on every shop router. Only `/health` and `/auth/login` are public |
| 4 | **Background + cron jobs** | `app/sales.py`: the receipt PDF renders in a background task, so the sale returns at once. `app/reports.py`: APScheduler cron at 22:00 `Asia/Karachi` builds the day's report, logged in `job_log` (`GET /reports/jobs`) |
| 5 | **Reporting: PDF** | `app/pdf.py` + WeasyPrint. Urdu Nastaliq is shaped correctly with the bundled Noto Nastaliq Urdu font, table rows never split across pages, and pages are numbered |
| 6 | **Caching** | `report_cache`: one PDF per day, reused while a fingerprint of that day's sales, the khata and the products is unchanged (`X-Cache: HIT/MISS`) |
| 7 | **LLM integration**: validation and cost log | `app/ai_orders.py`. The model only extracts `{name, qty}` as JSON, validated with Pydantic and retried once if invalid. Prices and matching stay in our code. Every call is logged with tokens, latency and cost in `llm_log` (`GET /ai/usage`) |

## API

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/health` | public |
| POST | `/auth/login` | public → `access_token` |
| GET/POST | `/products` | list / create |
| GET/PUT/DELETE | `/products/{id}` | delete is refused (409) once the product has sales |
| GET | `/products/low-stock` | at or below `min_stock` |
| POST | `/sales` | `{items:[{product_id, qty}], payment: cash\|udhaar, customer_id}` → 201 · 409 if not enough stock |
| GET | `/sales?day=YYYY-MM-DD`, `/sales/{id}` | |
| GET | `/sales/{id}/receipt` | PDF, or 202 while it is still rendering |
| GET/POST | `/customers` | with live udhaar balance |
| GET | `/customers/{id}/khata` | every credit sale and payment |
| POST | `/customers/{id}/payments` | 400 if more than the balance owed |
| GET | `/reports/daily?day=` | PDF, cached |
| GET | `/reports/daily/summary?day=` | the same numbers as JSON |
| GET | `/reports/jobs` | cron and background job log |
| POST | `/ai/parse-order` | text → draft bill |
| GET | `/ai/usage` | LLM cost log |

## Tests and CI

`pytest -q` runs 8 end-to-end tests on a throwaway database. They cover auth, product validation, stock reduction and receipt PDF, the oversell rollback, udhaar balance and over-payment, report caching and invalidation, the cron job, and AI matching in mock mode.

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the tests. It then runs the demo path against a live server, with a **real Groq model** for the AI step when the `GROQ_API_KEY` secret is set, and uploads the PDFs it produced as an artifact.

## Security notes

- No secrets in Git. `.env`, the database, receipts and reports are all gitignored.
- The demo customers are made up. Real customer names and phone numbers stay in the local database only.
- Change `OWNER_PASSWORD` and `JWT_SECRET` before using this in the shop.

Built with AI assistance (Claude), which this capstone's brief allows ("AI help is allowed and encouraged — but you must understand every line").
