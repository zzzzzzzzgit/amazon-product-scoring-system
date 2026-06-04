import sqlite3
import json
import time
import os
from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asin TEXT NOT NULL,
    site TEXT NOT NULL,
    title TEXT,
    url TEXT,
    image_url TEXT,
    brand TEXT,
    price REAL,
    currency TEXT,
    rating REAL,
    review_count INTEGER,
    bsr INTEGER,
    bsr_category TEXT,
    category_path TEXT,
    dimensions TEXT,
    weight_kg REAL,
    volume_cm3 REAL,
    material TEXT,
    hs_code TEXT,
    shipping_type TEXT,
    is_fba INTEGER DEFAULT 0,
    is_amazon_seller INTEGER DEFAULT 0,
    seller_name TEXT,
    wipo_registered INTEGER,
    wipo_country TEXT,
    wipo_checked_at REAL,
    listing_date TEXT,
    bullet_points TEXT,
    scraped_at REAL NOT NULL,
    UNIQUE(asin, site)
);

CREATE TABLE IF NOT EXISTS bsr_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asin TEXT NOT NULL,
    site TEXT NOT NULL,
    bsr INTEGER,
    price REAL,
    rating REAL,
    review_count INTEGER,
    snapshot_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS anchor_asins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asin TEXT NOT NULL,
    site TEXT NOT NULL,
    category TEXT,
    daily_sales REAL NOT NULL,
    bsr INTEGER,
    source TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS scoring_weights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_name TEXT NOT NULL DEFAULT 'default',
    category TEXT NOT NULL DEFAULT 'all',
    version INTEGER NOT NULL DEFAULT 1,
    weights_json TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS human_selections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_name TEXT NOT NULL,
    asin TEXT NOT NULL,
    site TEXT NOT NULL,
    selected INTEGER NOT NULL DEFAULT 0,
    modified_fields TEXT,
    snapshot_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wipo_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    brand TEXT NOT NULL,
    country TEXT NOT NULL,
    registered INTEGER NOT NULL,
    checked_at REAL NOT NULL,
    UNIQUE(brand, country)
);

CREATE TABLE IF NOT EXISTS proxy_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proxy_url TEXT NOT NULL,
    requests_today INTEGER DEFAULT 0,
    last_used REAL,
    cooldown_until REAL,
    total_success INTEGER DEFAULT 0,
    total_fail INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_products_asin ON products(asin, site);
CREATE INDEX IF NOT EXISTS idx_bsr_snapshots_asin ON bsr_snapshots(asin, site, snapshot_at);
CREATE INDEX IF NOT EXISTS idx_anchor_asins_cat ON anchor_asins(site, category);
CREATE INDEX IF NOT EXISTS idx_human_selections_user ON human_selections(user_name, snapshot_date);
CREATE INDEX IF NOT EXISTS idx_wipo_cache_lookup ON wipo_cache(brand, country);
"""


def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def init_db():
    db = get_db()
    db.close()
