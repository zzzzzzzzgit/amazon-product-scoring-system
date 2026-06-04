import os
import time
import json
import threading
from datetime import datetime

from flask import Flask, request, jsonify, send_file
from flask_cors import CORS

from models import init_db, get_db
from scraper import scan_category, scrape_detail, check_wipo, spider_fission, save_product
from bsr_model import fit_category, estimate_sales_with_confidence, add_anchor, get_model_for_asin, batch_estimate
from scoring import (
    compute_scores, update_weights_from_selections, record_human_selection,
    list_weight_versions, rollback_weight, get_active_weights
)
from profit import calc_unit_profit, calc_full_metrics
from history import take_snapshot, take_batch_snapshots, get_history, get_trend, export_history_excel
from export import export_products, export_scored_products

app = Flask(__name__)
CORS(app)

init_db()

# ── Scraping endpoints ──

@app.route('/api/scan_category', methods=['POST'])
def api_scan_category():
    data = request.json
    url = data.get('url', '')
    site = data.get('site', 'UK')
    max_pages = min(data.get('max_pages', 5), 10)

    if not url:
        return jsonify({'error': 'url required'}), 400

    products = scan_category(url, site, max_pages)
    # Save to DB
    for p in products:
        p['scraped_at'] = time.time()
        save_product(p)

    return jsonify({'products': products, 'count': len(products)})


@app.route('/api/scrape_detail', methods=['POST'])
def api_scrape_detail():
    data = request.json
    asin = data.get('asin', '')
    site = data.get('site', 'UK')

    if not asin:
        return jsonify({'error': 'asin required'}), 400

    detail = scrape_detail(asin, site)
    if detail:
        save_product(detail)
        return jsonify({'product': detail})
    return jsonify({'error': 'failed to scrape'}), 500


@app.route('/api/spider_fission', methods=['POST'])
def api_spider_fission():
    data = request.json
    start_asin = data.get('asin', '')
    site = data.get('site', 'UK')
    max_products = min(data.get('max_products', 50), 200)
    depth = min(data.get('depth', 1), 3)

    if not start_asin:
        return jsonify({'error': 'asin required'}), 400

    products = spider_fission(start_asin, site, max_products, depth)
    for p in products:
        save_product(p)

    return jsonify({'products': products, 'count': len(products)})


@app.route('/api/batch_scrape', methods=['POST'])
def api_batch_scrape():
    data = request.json
    asins = data.get('asins', [])
    site = data.get('site', 'UK')

    if not asins:
        return jsonify({'error': 'asins required'}), 400

    results = []
    for asin in asins:
        detail = scrape_detail(asin, site)
        if detail:
            save_product(detail)
            results.append(detail)
        time.sleep(3)

    return jsonify({'products': results, 'count': len(results)})


# ── WIPO ──

@app.route('/api/check_wipo', methods=['POST'])
def api_check_wipo():
    data = request.json
    brand = data.get('brand', '')
    country = data.get('country', 'GB')

    if not brand:
        return jsonify({'error': 'brand required'}), 400

    result = check_wipo(brand, country)
    return jsonify({'brand': brand, 'country': country, 'registered': result})


# ── BSR / Sales estimation ──

@app.route('/api/bsr/estimate', methods=['POST'])
def api_bsr_estimate():
    data = request.json
    asin = data.get('asin', '')
    site = data.get('site', 'UK')

    bsr, model = get_model_for_asin(asin, site)
    if not model:
        return jsonify({'error': 'insufficient anchor data for this category', 'bsr': bsr}), 400

    result = estimate_sales_with_confidence(bsr, model)
    result['asin'] = asin
    result['bsr'] = bsr
    return jsonify(result)


@app.route('/api/bsr/add_anchor', methods=['POST'])
def api_bsr_add_anchor():
    data = request.json
    required = ['asin', 'site', 'daily_sales']
    for k in required:
        if k not in data:
            return jsonify({'error': f'{k} required'}), 400

    add_anchor(
        asin=data['asin'],
        site=data.get('site', 'UK'),
        daily_sales=data['daily_sales'],
        bsr=data.get('bsr'),
        category=data.get('category', 'default'),
        source=data.get('source', 'manual'),
    )
    return jsonify({'ok': True})


@app.route('/api/bsr/batch_estimate', methods=['POST'])
def api_bsr_batch_estimate():
    data = request.json
    products = data.get('products', [])
    site = data.get('site', 'UK')

    if not products:
        db = get_db()
        rows = db.execute('SELECT * FROM products WHERE site=? ORDER BY scraped_at DESC LIMIT 100', (site,)).fetchall()
        db.close()
        products = [dict(r) for r in rows]

    results = batch_estimate(products, site)
    return jsonify({'products': results, 'count': len(results)})


# ── Scoring ──

@app.route('/api/scoring/compute', methods=['POST'])
def api_scoring_compute():
    data = request.json
    products = data.get('products', [])
    user_name = data.get('user_name', 'default')
    category = data.get('category', 'all')

    if not products:
        db = get_db()
        rows = db.execute('SELECT * FROM products ORDER BY scraped_at DESC LIMIT 200').fetchall()
        db.close()
        products = [dict(r) for r in rows]

    results = compute_scores(products, user_name, category)
    return jsonify({'products': results, 'count': len(results)})


@app.route('/api/scoring/record_selection', methods=['POST'])
def api_scoring_record_selection():
    data = request.json
    record_human_selection(
        user_name=data.get('user_name', 'default'),
        asin=data['asin'],
        site=data.get('site', 'UK'),
        selected=data.get('selected', 1),
        modified_fields=data.get('modified_fields'),
    )
    return jsonify({'ok': True})


@app.route('/api/scoring/update_weights', methods=['POST'])
def api_scoring_update_weights():
    data = request.json
    new_weights = update_weights_from_selections(
        user_name=data.get('user_name', 'default'),
        category=data.get('category', 'all'),
        learning_rate=data.get('learning_rate', 0.1),
    )
    return jsonify({'weights': new_weights})


@app.route('/api/scoring/weights', methods=['GET'])
def api_scoring_weights():
    user_name = request.args.get('user_name', 'default')
    category = request.args.get('category', 'all')
    weights = get_active_weights(user_name, category)
    versions = list_weight_versions(user_name, category)
    return jsonify({'active_weights': weights, 'versions': versions})


@app.route('/api/scoring/rollback', methods=['POST'])
def api_scoring_rollback():
    data = request.json
    rollback_weight(
        version=data['version'],
        user_name=data.get('user_name', 'default'),
        category=data.get('category', 'all'),
    )
    return jsonify({'ok': True})


# ── Profit ──

@app.route('/api/profit/unit', methods=['POST'])
def api_profit_unit():
    data = request.json
    result = calc_unit_profit(
        price=data.get('price', 0),
        cost=data.get('cost', 0),
        weight_kg=data.get('weight_kg'),
        dimensions=data.get('dimensions'),
        category_path=data.get('category_path'),
        site=data.get('site', 'UK'),
        freight_per_unit=data.get('freight_per_unit', 0),
        ad_spend_per_unit=data.get('ad_spend_per_unit', 0),
        return_rate=data.get('return_rate', 0.03),
        storage_per_unit=data.get('storage_per_unit', 0),
    )
    if result:
        return jsonify(result)
    return jsonify({'error': 'invalid input'}), 400


@app.route('/api/profit/full', methods=['POST'])
def api_profit_full():
    data = request.json
    result = calc_full_metrics(
        product=data,
        cost=data.get('cost'),
        quantity=data.get('quantity'),
        procurement_cost=data.get('procurement_cost'),
        freight_cost=data.get('freight_cost'),
        payment_date=data.get('payment_date'),
        payback_date=data.get('payback_date'),
    )
    if result:
        return jsonify(result)
    return jsonify({'error': 'invalid input'}), 400


# ── History ──

@app.route('/api/history/snapshot', methods=['POST'])
def api_history_snapshot():
    data = request.json
    take_snapshot(
        asin=data['asin'],
        site=data.get('site', 'UK'),
        bsr=data.get('bsr'),
        price=data.get('price'),
        rating=data.get('rating'),
        review_count=data.get('review_count'),
    )
    return jsonify({'ok': True})


@app.route('/api/history/batch_snapshot', methods=['POST'])
def api_history_batch_snapshot():
    data = request.json
    products = data.get('products', [])
    take_batch_snapshots(products)
    return jsonify({'ok': True, 'count': len(products)})


@app.route('/api/history/get', methods=['GET'])
def api_history_get():
    asin = request.args.get('asin')
    site = request.args.get('site', 'UK')
    days = int(request.args.get('days', 30))

    if not asin:
        return jsonify({'error': 'asin required'}), 400

    rows = get_history(asin, site, days)
    return jsonify({'history': rows, 'count': len(rows)})


@app.route('/api/history/trend', methods=['GET'])
def api_history_trend():
    asin = request.args.get('asin')
    site = request.args.get('site', 'UK')
    metric = request.args.get('metric', 'bsr')
    days = int(request.args.get('days', 30))

    if not asin:
        return jsonify({'error': 'asin required'}), 400

    trend = get_trend(asin, site, metric, days)
    return jsonify({'trend': trend})


@app.route('/api/history/export', methods=['POST'])
def api_history_export():
    data = request.json
    path = export_history_excel(
        asins=data.get('asins', []),
        site=data.get('site', 'UK'),
    )
    return send_file(path, as_attachment=True)


# ── Export ──

@app.route('/api/export/products', methods=['POST'])
def api_export_products():
    data = request.json
    products = data.get('products', [])

    if not products:
        db = get_db()
        rows = db.execute('SELECT * FROM products ORDER BY scraped_at DESC LIMIT 500').fetchall()
        db.close()
        products = [dict(r) for r in rows]

    # Compute scores and profit before export
    products = export_scored_products(products, data.get('user_name', 'default'), data.get('cost_map'))

    filepath = export_products(products)
    return send_file(filepath, as_attachment=True)


@app.route('/api/export/compare', methods=['POST'])
def api_export_compare():
    """Export with machine scores side-by-side with human selections for comparison."""
    data = request.json
    user_name = data.get('user_name', 'default')

    db = get_db()
    all_products = db.execute('SELECT * FROM products ORDER BY scraped_at DESC LIMIT 500').fetchall()
    db.close()

    products = [dict(r) for r in all_products]
    products = export_scored_products(products, user_name, data.get('cost_map'))

    filepath = export_products(products)
    return send_file(filepath, as_attachment=True)


# ── Products CRUD ──

@app.route('/api/products', methods=['GET'])
def api_products_list():
    site = request.args.get('site', 'UK')
    limit = min(int(request.args.get('limit', 100)), 1000)
    offset = int(request.args.get('offset', 0))

    db = get_db()
    total = db.execute('SELECT COUNT(*) as c FROM products WHERE site=?', (site,)).fetchone()['c']
    rows = db.execute(
        'SELECT * FROM products WHERE site=? ORDER BY scraped_at DESC LIMIT ? OFFSET ?',
        (site, limit, offset)
    ).fetchall()
    db.close()

    return jsonify({
        'products': [dict(r) for r in rows],
        'total': total,
        'limit': limit,
        'offset': offset,
    })


@app.route('/api/products/<asin>', methods=['GET'])
def api_product_get(asin):
    site = request.args.get('site', 'UK')
    db = get_db()
    row = db.execute(
        'SELECT * FROM products WHERE asin=? AND site=?',
        (asin, site)
    ).fetchone()
    db.close()

    if row:
        return jsonify(dict(row))
    return jsonify({'error': 'not found'}), 404


# ── Stats ──

@app.route('/api/products/batch', methods=['POST'])
def api_products_batch_save():
    data = request.json
    products = data.get('products', [])
    if not products:
        return jsonify({'error': 'products required'}), 400

    for p in products:
        p.setdefault('scraped_at', time.time())
        save_product(p)

    return jsonify({'ok': True, 'count': len(products)})


@app.route('/api/stats', methods=['GET'])
def api_stats():
    db = get_db()
    product_count = db.execute('SELECT COUNT(*) as c FROM products').fetchone()['c']
    snapshot_count = db.execute('SELECT COUNT(*) as c FROM bsr_snapshots').fetchone()['c']
    anchor_count = db.execute('SELECT COUNT(*) as c FROM anchor_asins').fetchone()['c']
    db.close()

    return jsonify({
        'total_products': product_count,
        'total_snapshots': snapshot_count,
        'total_anchors': anchor_count,
    })


# ── Daily scheduled tasks ──

def daily_backup():
    """Daily task: take snapshots of all tracked products and update weights."""
    db = get_db()
    products = db.execute('SELECT asin, site, bsr, price, rating, review_count FROM products').fetchall()
    db.close()
    take_batch_snapshots([dict(r) for r in products])


@app.route('/api/run_daily', methods=['POST'])
def api_run_daily():
    thread = threading.Thread(target=daily_backup)
    thread.start()
    return jsonify({'ok': True, 'message': 'daily tasks started'})


if __name__ == '__main__':
    print("Amazon Follow-Selling System Server")
    print("Starting on http://127.0.0.1:5000")
    app.run(host='127.0.0.1', port=5000, debug=True)
