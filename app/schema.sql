-- Whole schema. Safe to run on every start: it only creates what is missing.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,              -- English / Roman Urdu, e.g. "Sugar (cheeni)"
    urdu_name   TEXT    NOT NULL DEFAULT '',   -- e.g. "چینی"
    aliases     TEXT    NOT NULL DEFAULT '',   -- comma list the AI matcher also accepts
    unit        TEXT    NOT NULL DEFAULT 'pcs',
    price       INTEGER NOT NULL CHECK (price >= 0),   -- rupees
    stock       REAL    NOT NULL DEFAULT 0 CHECK (stock >= 0),
    min_stock   REAL    NOT NULL DEFAULT 0,
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS customers (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name   TEXT NOT NULL,
    phone  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sales (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT    NOT NULL,                 -- local shop time, ISO
    day         TEXT    NOT NULL,                 -- YYYY-MM-DD, local shop time
    customer_id INTEGER REFERENCES customers(id),
    payment     TEXT    NOT NULL CHECK (payment IN ('cash', 'udhaar')),
    total       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sales_day ON sales(day);

CREATE TABLE IF NOT EXISTS sale_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id     INTEGER NOT NULL REFERENCES sales(id),
    product_id  INTEGER NOT NULL REFERENCES products(id),
    qty         REAL    NOT NULL CHECK (qty > 0),
    unit_price  INTEGER NOT NULL,
    line_total  INTEGER NOT NULL
);

-- Udhaar khata: + amount = customer owes more (credit sale), - amount = payment received
CREATE TABLE IF NOT EXISTS ledger (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    sale_id     INTEGER REFERENCES sales(id),
    amount      INTEGER NOT NULL,
    kind        TEXT    NOT NULL CHECK (kind IN ('sale', 'payment')),
    note        TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL,
    day         TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_customer ON ledger(customer_id);

-- Caching: one rendered PDF per day, valid while its fingerprint matches the data
CREATE TABLE IF NOT EXISTS report_cache (
    day          TEXT PRIMARY KEY,
    fingerprint  TEXT NOT NULL,
    path         TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

-- What the cron / background jobs did
CREATE TABLE IF NOT EXISTS job_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    job     TEXT NOT NULL,
    status  TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT '',
    at      TEXT NOT NULL
);

-- LLM cost log
CREATE TABLE IF NOT EXISTS llm_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    at                TEXT    NOT NULL,
    model             TEXT    NOT NULL,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms        INTEGER NOT NULL DEFAULT 0,
    cost_usd          REAL    NOT NULL DEFAULT 0,
    ok                INTEGER NOT NULL
);
