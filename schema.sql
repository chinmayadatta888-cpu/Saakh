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

CREATE TABLE IF NOT EXISTS product_costs (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    product TEXT NOT NULL,
    unit TEXT NOT NULL,
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    source TEXT NOT NULL DEFAULT 'self_reported',
    source_entry_id INTEGER REFERENCES entries(id),
    recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS business_cash_positions (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    amount REAL NOT NULL CHECK (amount >= 0),
    source TEXT NOT NULL DEFAULT 'self_reported',
    recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS business_commitments (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    kind TEXT NOT NULL CHECK (kind IN ('expected_cash_in', 'expected_cash_out', 'supplier_due', 'pending_order')),
    amount REAL NOT NULL CHECK (amount >= 0),
    party TEXT,
    description TEXT,
    due_on TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS founder_undo_state (
    founder_id INTEGER PRIMARY KEY REFERENCES founders(id),
    available_turn_id INTEGER,
    last_undone_turn_id INTEGER
);

CREATE INDEX IF NOT EXISTS idx_product_costs_founder_product
    ON product_costs(founder_id, product, recorded_at);
CREATE INDEX IF NOT EXISTS idx_business_commitments_founder_due
    ON business_commitments(founder_id, status, due_on);

-- Price facts found online: numbers and links only, never page text. Old rows are kept to compare over time.
CREATE TABLE IF NOT EXISTS price_facts (
    id INTEGER PRIMARY KEY,
    item TEXT NOT NULL,
    region TEXT NOT NULL,
    unit TEXT NOT NULL,
    low REAL NOT NULL CHECK (low > 0),
    high REAL NOT NULL CHECK (high >= low),
    as_of TEXT NOT NULL,
    source_url TEXT NOT NULL,
    found_by TEXT NOT NULL CHECK (found_by IN ('web_search', 'live_mandi'))
);

CREATE INDEX IF NOT EXISTS idx_price_facts_item ON price_facts(item, region, unit, as_of);

-- One row per paid search credit, to limit each visitor and the month.
CREATE TABLE IF NOT EXISTS price_searches (
    id INTEGER PRIMARY KEY,
    visitor INTEGER NOT NULL,
    item TEXT NOT NULL,
    searched_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- What Saakh remembers about one persona (app/memory.py). Columns marked "encrypted" hold text from app/secretbox.py.
CREATE TABLE IF NOT EXISTS preferences (
    founder_id INTEGER PRIMARY KEY REFERENCES founders(id),
    user_name TEXT,                     -- encrypted
    address TEXT CHECK (address IN ('none', 'sir', 'garu', 'anna', 'akka', 'custom')),
    address_custom TEXT,                -- encrypted
    assistant_name TEXT,                -- encrypted
    reply_length TEXT NOT NULL DEFAULT 'normal' CHECK (reply_length IN ('short', 'normal', 'detailed')),
    formality TEXT NOT NULL DEFAULT 'normal' CHECK (formality IN ('polite', 'normal', 'casual')),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    kind TEXT NOT NULL CHECK (kind IN ('business_type', 'location', 'product', 'customer_due', 'goal', 'constraint', 'decision')),
    details TEXT NOT NULL,              -- encrypted JSON: name, text, cost, price, unit, amount
    source TEXT NOT NULL DEFAULT 'user_said' CHECK (source = 'user_said'),
    confidence TEXT NOT NULL DEFAULT 'clear' CHECK (confidence IN ('clear', 'unsure')),
    said_on TEXT NOT NULL
);

-- The words of a call, kept only until its notes are written.
CREATE TABLE IF NOT EXISTS call_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    session_id TEXT NOT NULL REFERENCES conversation_sessions(id),
    language TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,              -- encrypted
    said_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_notes (
    id INTEGER PRIMARY KEY,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    session_id TEXT NOT NULL REFERENCES conversation_sessions(id),
    call_date TEXT NOT NULL,
    language TEXT NOT NULL,
    summary TEXT NOT NULL,              -- encrypted JSON list of 2 or 3 lines
    open_items TEXT NOT NULL,           -- encrypted JSON list
    made_by TEXT NOT NULL CHECK (made_by IN ('model', 'python'))
);

CREATE TABLE IF NOT EXISTS active_days (
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    day TEXT NOT NULL,
    PRIMARY KEY (founder_id, day)
);

CREATE INDEX IF NOT EXISTS idx_facts_founder ON facts(founder_id);
CREATE INDEX IF NOT EXISTS idx_call_messages_call ON call_messages(founder_id, session_id);
CREATE INDEX IF NOT EXISTS idx_call_notes_founder ON call_notes(founder_id);

-- Private report cards. The link holds a random token, and only its hash is kept here. No numbers are
-- stored: a card is a question with fixed dates, answered from the entries each time it is opened.
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    token_hash TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    period TEXT,
    start_on TEXT,
    end_on TEXT NOT NULL,
    language TEXT NOT NULL,
    created_at TEXT NOT NULL,           -- UTC
    expires_at TEXT NOT NULL            -- UTC
);
CREATE INDEX IF NOT EXISTS idx_cards_founder ON cards(founder_id, created_at);

-- The public business card: only what the owner approved, under its own random address.
CREATE TABLE IF NOT EXISTS business_cards (
    founder_id INTEGER PRIMARY KEY REFERENCES founders(id),
    slug TEXT NOT NULL UNIQUE,
    content TEXT NOT NULL,
    language TEXT NOT NULL,
    approved_at TEXT NOT NULL
);

-- The simulated SMS messages in the phone.
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    founder_id INTEGER NOT NULL REFERENCES founders(id),
    card_id INTEGER REFERENCES cards(id),
    kind TEXT NOT NULL,
    language TEXT NOT NULL,
    content TEXT NOT NULL,              -- encrypted, as it holds the link
    created_at TEXT NOT NULL,           -- UTC
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_founder ON messages(founder_id, id);
