import os
import json

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')
DB_PATH = os.path.join(DATA_DIR, 'amz.db')
EXPORT_DIR = os.path.join(DATA_DIR, 'exports')
SNAPSHOT_DIR = os.path.join(DATA_DIR, 'snapshots')

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(EXPORT_DIR, exist_ok=True)
os.makedirs(SNAPSHOT_DIR, exist_ok=True)

PROXY_LIST_FILE = os.path.join(DATA_DIR, 'proxies.txt')

DEFAULT_PROXIES = [
    "http://127.0.0.1:10809",
]

# Rate limiting per IP
MAX_REQUESTS_PER_IP_PER_DAY = 30
COOLDOWN_HOURS = 4
BACKOFF_SECONDS = [60, 120, 240]

# WIPO cache duration (10 years in seconds)
WIPO_CACHE_DURATION = 10 * 365 * 24 * 3600

# Scraper settings
REQUEST_DELAY_MIN = 3.0
REQUEST_DELAY_MAX = 5.0
MAX_RETRIES = 3

# BSR model
MIN_ANCHOR_ASINS = 8

# Amazon sites
SITES = {
    "UK": {"domain": "amazon.co.uk", "vat": 0.20, "currency": "GBP"},
    "DE": {"domain": "amazon.de", "vat": 0.19, "currency": "EUR"},
    "CA": {"domain": "amazon.ca", "vat": 0.05, "currency": "CAD"},
    "US": {"domain": "amazon.com", "vat": 0.00, "currency": "USD"},
    "SA": {"domain": "amazon.sa", "vat": 0.15, "currency": "SAR"},
}

# FBA fee tiers by size (simplified, UK example)
FBA_SIZE_TIERS = {
    "small_standard": {"max_dim": (35, 25, 5), "max_weight": 1.0, "fee": 2.50},
    "large_standard": {"max_dim": (45, 35, 20), "max_weight": 9.0, "fee": 3.80},
    "oversize": {"max_dim": (float("inf"), float("inf"), float("inf")), "max_weight": 30.0, "fee": 5.50},
}

# Commission rates by category (simplified)
COMMISSION_RATES = {
    "default": 0.15,
    "Electronics": 0.08,
    "Books": 0.15,
    "Clothing": 0.15,
    "Home": 0.15,
    "Toys": 0.15,
    "Sports": 0.15,
    "Beauty": 0.15,
    "Health": 0.15,
    "Kitchen": 0.15,
    "Garden": 0.15,
    "Automotive": 0.12,
    "Jewelry": 0.20,
}


def load_proxies():
    if os.path.exists(PROXY_LIST_FILE):
        with open(PROXY_LIST_FILE, 'r') as f:
            return [line.strip() for line in f if line.strip() and not line.startswith('#')]
    return DEFAULT_PROXIES


def save_proxies(proxies):
    with open(PROXY_LIST_FILE, 'w') as f:
        for p in proxies:
            f.write(p + '\n')
