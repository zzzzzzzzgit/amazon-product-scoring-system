import re
import time
import random
import json
import hashlib
from datetime import datetime
from urllib.parse import urljoin, urlparse, parse_qs
import requests
from bs4 import BeautifulSoup
from lxml import html

from config import (
    SITES, MAX_REQUESTS_PER_IP_PER_DAY, COOLDOWN_HOURS,
    BACKOFF_SECONDS, REQUEST_DELAY_MIN, REQUEST_DELAY_MAX, MAX_RETRIES,
    WIPO_CACHE_DURATION
)
from models import get_db

HEADERS_TEMPLATES = [
    {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    },
    {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
    },
]


class ProxyManager:
    def __init__(self):
        self.proxies = []
        self.idx = 0
        self.lock = __import__('threading').Lock()
        self._load()

    def _load(self):
        from config import load_proxies
        self.proxies = load_proxies()
        self.used = set()
        self.cooldowns = {}
        random.shuffle(self.proxies)

    def next(self):
        with self.lock:
            now = time.time()
            available = []
            for p in self.proxies:
                if p in self.cooldowns and self.cooldowns[p] > now:
                    continue
                available.append(p)
            if not available:
                # All on cooldown, wait for soonest
                waits = [(p, self.cooldowns.get(p, 0) - now) for p in self.proxies]
                waits.sort(key=lambda x: x[1])
                sleep_time = max(waits[0][1], 1)
                time.sleep(sleep_time)
                return self.next()
            p = random.choice(available)
            return p

    def mark_success(self, proxy):
        pass

    def mark_429(self, proxy, attempt):
        with self.lock:
            cooldown = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
            self.cooldowns[proxy] = time.time() + cooldown

    def mark_fail(self, proxy):
        with self.lock:
            self.cooldowns[proxy] = time.time() + COOLDOWN_HOURS * 3600


proxy_manager = ProxyManager()


def get_headers():
    return random.choice(HEADERS_TEMPLATES).copy()


def fetch(url, site="UK", retries=MAX_RETRIES):
    domain = SITES.get(site, SITES["UK"])["domain"]
    base_url = f"https://www.{domain}"
    full_url = urljoin(base_url, url) if not url.startswith("http") else url

    for attempt in range(retries):
        proxy = proxy_manager.next()
        proxies = {"http": proxy, "https": proxy} if proxy else None
        headers = get_headers()

        try:
            time.sleep(random.uniform(REQUEST_DELAY_MIN, REQUEST_DELAY_MAX))
            resp = requests.get(full_url, headers=headers, proxies=proxies, timeout=30, verify=False)

            if resp.status_code == 429:
                proxy_manager.mark_429(proxy, attempt)
                continue

            if resp.status_code == 200:
                proxy_manager.mark_success(proxy)
                return resp

            if resp.status_code in (404, 410):
                return None

            proxy_manager.mark_fail(proxy)

        except requests.RequestException:
            proxy_manager.mark_fail(proxy)
            continue

    return None


def scan_category(category_url, site="UK", max_pages=5):
    products = []
    for page in range(1, max_pages + 1):
        url = f"{category_url}&page={page}" if "?" in category_url else f"{category_url}?page={page}"
        resp = fetch(url, site)
        if not resp:
            break

        tree = html.fromstring(resp.content)
        asins = set()

        # Extract ASINs from search results
        for el in tree.xpath('//div[@data-asin]'):
            asin = el.get('data-asin', '').strip()
            if asin and asin != 'null':
                asins.add(asin)

        # Fallback: find all ASIN patterns in hrefs
        if not asins:
            asin_pattern = re.compile(r'/dp/(B[A-Z0-9]{9})')
            for link in tree.xpath('//a/@href'):
                m = asin_pattern.search(link)
                if m:
                    asins.add(m.group(1))

        for asin in asins:
            info = extract_listing_info(tree, asin)
            info['asin'] = asin
            info['site'] = site
            products.append(info)

        if not asins:
            break

    return products


def extract_listing_info(tree, asin):
    info = {}
    base_xpath = f'//div[@data-asin="{asin}"]'

    title_el = tree.xpath(f'{base_xpath}//h2//span/text()')
    info['title'] = title_el[0].strip() if title_el else ''

    price_whole = tree.xpath(f'{base_xpath}//span[@class="a-price-whole"]/text()')
    price_fraction = tree.xpath(f'{base_xpath}//span[@class="a-price-fraction"]/text()')
    if price_whole:
        price = price_whole[0].replace(',', '').replace('\xa0', '')
        if price_fraction:
            price += '.' + price_fraction[0]
        info['price'] = float(price)

    img_el = tree.xpath(f'{base_xpath}//img/@src')
    info['image_url'] = img_el[0] if img_el else ''

    rating_el = tree.xpath(f'{base_xpath}//span[contains(@class,"a-icon-alt")]/text()')
    if rating_el:
        m = re.search(r'([\d.]+)', rating_el[0])
        info['rating'] = float(m.group(1)) if m else None

    review_el = tree.xpath(f'{base_xpath}//span[contains(@class,"a-size-base") and contains(text(),",")]/text()')
    if review_el:
        info['review_count'] = int(review_el[0].replace(',', '').strip())

    link_el = tree.xpath(f'{base_xpath}//a[@class="a-link-normal s-line-clamp-2 s-link-style a-text-normal"]/@href')
    if not link_el:
        link_el = tree.xpath(f'//a[contains(@href,"/dp/{asin}")]/@href')
    info['url'] = link_el[0] if link_el else f'/dp/{asin}'

    return info


def scrape_detail(asin, site="UK"):
    url = f"/dp/{asin}"
    resp = fetch(url, site)
    if not resp:
        return None

    tree = html.fromstring(resp.content)
    soup = BeautifulSoup(resp.content, 'lxml')
    info = {'asin': asin, 'site': site}

    # Title
    title = tree.xpath('//span[@id="productTitle"]/text()')
    info['title'] = title[0].strip() if title else ''

    # Price
    for price_id in ['priceblock_ourprice', 'priceblock_dealprice', 'corePrice_desktop']:
        price_el = tree.xpath(f'//span[@id="{price_id}"]/text()')
        if price_el:
            info['price'] = float(re.sub(r'[^\d.]', '', price_el[0]))
            break

    # Deal price
    if not info.get('price'):
        deal_el = tree.xpath('//span[contains(@class,"a-price")]/span[@class="a-offscreen"]/text()')
        if deal_el:
            info['price'] = float(re.sub(r'[^\d.]', '', deal_el[0]))

    # BSR
    bsr_el = tree.xpath('//th[contains(text(),"Best Sellers Rank")]/following-sibling::td//text()')
    if not bsr_el:
        bsr_el = tree.xpath('//span[contains(text(),"Best Sellers Rank")]/following-sibling::span/text()')
    if not bsr_el:
        bsr_text = tree.xpath('//*[@id="detailBulletsWrapper_feature_div"]//text()')
        bsr_text = ' '.join(bsr_text) if bsr_text else ''
        bsr_match = re.search(r'#([\d,]+)\s+in\s+([^(]+)', bsr_text)
        if bsr_match:
            info['bsr'] = int(bsr_match.group(1).replace(',', ''))
            info['bsr_category'] = bsr_match.group(2).strip()

    if bsr_el:
        bsr_text = ' '.join(bsr_el)
        bsr_match = re.search(r'#?([\d,]+)\s+in\s+([^(]+)', bsr_text)
        if bsr_match:
            info['bsr'] = int(bsr_match.group(1).replace(',', ''))
            info['bsr_category'] = bsr_match.group(2).strip()

    # Rating & reviews
    rating_el = tree.xpath('//span[@data-hook="rating-out-of-text"]/text()')
    if not rating_el:
        rating_el = tree.xpath('//i[contains(@class,"a-icon-star")]/span/text()')
    if rating_el:
        m = re.search(r'([\d.]+)', rating_el[0])
        info['rating'] = float(m.group(1)) if m else None

    review_el = tree.xpath('//span[@id="acrCustomerReviewText"]/text()')
    if review_el:
        info['review_count'] = int(re.sub(r'[^\d]', '', review_el[0]))

    # Brand
    brand_el = tree.xpath('//a[@id="bylineInfo"]/text()')
    if not brand_el:
        brand_el = tree.xpath('//tr[contains(th,"Brand")]/td//text()')
    if brand_el:
        info['brand'] = brand_el[0].strip()
        if info['brand'].lower().startswith('visit the'):
            info['brand'] = info['brand'].replace('Visit the', '').replace('Store', '').strip()

    # Bullet points
    bullets = tree.xpath('//div[@id="feature-bullets"]//span[@class="a-list-item"]/text()')
    info['bullet_points'] = json.dumps([b.strip() for b in bullets if b.strip()]) if bullets else '[]'

    # Dimensions and weight from product details
    detail_text = ' '.join(tree.xpath('//div[@id="detailBulletsWrapper_feature_div"]//text()'))
    if not detail_text:
        detail_text = ' '.join(tree.xpath('//table[@id="productDetails_detailBullets_sections1"]//text()'))

    dim_match = re.search(r'(\d+\.?\d*)\s*x\s*(\d+\.?\d*)\s*x\s*(\d+\.?\d*)\s*(cm|mm|inches)', detail_text)
    if dim_match:
        l, w, h = float(dim_match.group(1)), float(dim_match.group(2)), float(dim_match.group(3))
        if dim_match.group(4) == 'mm':
            l, w, h = l / 10, w / 10, h / 10
        elif dim_match.group(4) == 'inches':
            l, w, h = l * 2.54, w * 2.54, h * 2.54
        info['dimensions'] = json.dumps({'length_cm': l, 'width_cm': w, 'height_cm': h})
        info['volume_cm3'] = l * w * h

    wt_match = re.search(r'(\d+\.?\d*)\s*(kg|g|pounds|lbs)', detail_text)
    if wt_match:
        wt = float(wt_match.group(1))
        unit = wt_match.group(2)
        if unit == 'g':
            wt = wt / 1000
        elif unit in ('pounds', 'lbs'):
            wt = wt * 0.4536
        info['weight_kg'] = wt

    # Seller info
    seller_el = tree.xpath('//a[@id="sellerProfileTriggerId"]/text()')
    if not seller_el:
        seller_el = tree.xpath('//div[contains(text(),"Ships from")]/following-sibling::div/text()')
    info['seller_name'] = seller_el[0].strip() if seller_el else 'Amazon'
    info['is_amazon_seller'] = 1 if 'amazon' in info.get('seller_name', '').lower() else 0

    # FBA
    fba_el = tree.xpath('//span[contains(text(),"Fulfilled by Amazon") or contains(text(),"Dispatched from Amazon")]/text()')
    if not fba_el:
        fba_el = tree.xpath('//div[@id="fulfillerInfoFeature_feature_div"]//text()')
    info['is_fba'] = 1 if fba_el else 0

    # Category path
    cat_els = tree.xpath('//a[contains(@class,"a-link-normal") and contains(@href,"node=")]/text()')
    if cat_els:
        info['category_path'] = ' > '.join([c.strip() for c in cat_els])

    info['scraped_at'] = time.time()
    return info


def check_wipo(brand, country_code):
    db = get_db()
    row = db.execute(
        'SELECT registered, checked_at FROM wipo_cache WHERE brand=? AND country=?',
        (brand.lower(), country_code)
    ).fetchone()

    if row:
        if time.time() - row['checked_at'] < WIPO_CACHE_DURATION:
            return bool(row['registered'])

    registered = _query_wipo_api(brand, country_code)

    db.execute(
        'INSERT OR REPLACE INTO wipo_cache (brand, country, registered, checked_at) VALUES (?,?,?,?)',
        (brand.lower(), country_code, int(registered), time.time())
    )
    db.commit()
    db.close()
    return registered


def _query_wipo_api(brand, country_code):
    try:
        url = f"https://branddb.wipo.int/api/v1/brands/search"
        resp = requests.post(url, json={
            "query": brand,
            "country": country_code,
            "size": 1
        }, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            return len(data.get('results', [])) > 0
    except Exception:
        pass
    return False


def search_sellers_from_asin(asin, site="UK", max_sellers=20):
    url = f"/dp/{asin}"
    resp = fetch(url, site)
    if not resp:
        return []

    tree = html.fromstring(resp.content)
    sellers = []

    seller_links = tree.xpath('//a[contains(@href,"/stores/") or contains(@href,"/shop/")]/@href')
    for link in seller_links[:max_sellers]:
        seller_name = link.split('/')[-1]
        if 'amazon' not in seller_name.lower():
            sellers.append({
                'name': seller_name,
                'url': link,
                'asin': asin,
                'site': site
            })

    return sellers


def spider_fission(start_asin, site="UK", max_products=100, depth=2):
    collected = []
    queue = [(start_asin, 0)]
    seen_asins = set()
    seen_sellers = set()

    while queue and len(collected) < max_products:
        asin, current_depth = queue.pop(0)
        if asin in seen_asins:
            continue
        seen_asins.add(asin)

        detail = scrape_detail(asin, site)
        if detail:
            collected.append(detail)

        if current_depth < depth:
            sellers = search_sellers_from_asin(asin, site)
            for seller in sellers:
                if seller['name'] not in seen_sellers:
                    seen_sellers.add(seller['name'])

    return collected


def save_product(info):
    db = get_db()
    db.execute('''
        INSERT OR REPLACE INTO products
        (asin, site, title, url, image_url, brand, price, currency, rating,
         review_count, bsr, bsr_category, category_path, dimensions, weight_kg,
         volume_cm3, seller_name, is_amazon_seller, is_fba, wipo_registered,
         wipo_country, wipo_checked_at, bullet_points, scraped_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    ''', (
        info.get('asin'), info.get('site'), info.get('title'), info.get('url'),
        info.get('image_url'), info.get('brand'), info.get('price'),
        info.get('currency'), info.get('rating'), info.get('review_count'),
        info.get('bsr'), info.get('bsr_category'), info.get('category_path'),
        info.get('dimensions'), info.get('weight_kg'), info.get('volume_cm3'),
        info.get('seller_name'), info.get('is_amazon_seller', 0),
        info.get('is_fba', 0), info.get('wipo_registered'),
        info.get('wipo_country'), info.get('wipo_checked_at'),
        info.get('bullet_points'), info.get('scraped_at', time.time())
    ))
    db.commit()
    db.close()
