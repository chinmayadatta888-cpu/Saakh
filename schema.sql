CREATE TABLE IF NOT EXISTS founders (
    id INTEGER PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    language TEXT DEFAULT 'ta-IN',
    is_demo INTEGER DEFAULT 0,
    phone_hash TEXT,
    browser_token_hash TEXT,
    pin_hash TEXT,
    pin_failed INTEGER NOT NULL DEFAULT 0,
    pin_locked_until TEXT,
    consent_at TEXT,
    consent_version TEXT,
    share_card INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    channel TEXT NOT NULL,
    transcript TEXT,
    stt_mode TEXT,
    extraction TEXT,
    latency_ms INTEGER,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    turn_id INTEGER REFERENCES turns(id),
    entry_date TEXT NOT NULL,
    entry_type TEXT NOT NULL,
    item TEXT,
    person TEXT,
    quantity REAL,
    unit TEXT,
    unit_price REAL,
    amount REAL,
    source TEXT DEFAULT 'self_reported',
    grade TEXT DEFAULT 'C',
    prev_hash TEXT,
    hash TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS insights (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    turn_id INTEGER REFERENCES turns(id),
    rule TEXT NOT NULL,
    basis_json TEXT NOT NULL,
    text TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'ta-IN',
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversation_sessions (
    id TEXT PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    language TEXT NOT NULL,
    stage TEXT NOT NULL,
    state_json TEXT NOT NULL,
    started_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS open_threads (
    id TEXT PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    kind TEXT NOT NULL,
    entry_id INTEGER REFERENCES entries(id),
    params_json TEXT NOT NULL DEFAULT '{}',
    due_on TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
