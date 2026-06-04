import json
import time
import numpy as np
from models import get_db


# Feature extractors: each returns a 0-1 score
FEATURE_DEFS = {
    'price': {
        'weight': 0.15,
        'description': '价格合理性（低于同类均值得分高）',
    },
    'rating': {
        'weight': 0.10,
        'description': '评分（4星以上满分）',
    },
    'review_count': {
        'weight': 0.10,
        'description': '评论数（越多越稳定）',
    },
    'bsr_rank': {
        'weight': 0.20,
        'description': 'BSR排名（越靠前越好）',
    },
    'brand_registered': {
        'weight': 0.10,
        'description': '商标是否注册（注册=1）',
    },
    'margin': {
        'weight': 0.20,
        'description': '预估利润率',
    },
    'size_weight': {
        'weight': 0.10,
        'description': '尺寸重量合理性（越小越好运输）',
    },
    'is_fba': {
        'weight': 0.05,
        'description': 'FBA发货（FBA=1）',
    },
}


def _score_price(price, all_prices):
    if not price or not all_prices:
        return 0.5
    avg = np.mean(all_prices)
    if avg == 0:
        return 0.5
    return float(np.clip(1 - abs(price - avg) / avg, 0, 1))


def _score_rating(rating):
    if not rating:
        return 0.3
    return float(np.clip(rating / 5.0, 0, 1))


def _score_review_count(count, all_counts):
    if not count or not all_counts:
        return 0.3
    max_c = max(all_counts)
    if max_c == 0:
        return 0.3
    return float(np.clip(np.log1p(count) / np.log1p(max_c), 0, 1))


def _score_bsr(bsr, all_bsrs):
    if not bsr:
        return 0.3
    valid = [b for b in all_bsrs if b]
    if not valid:
        return 0.3
    max_b = max(valid)
    if max_b == 0:
        return 1.0
    return float(np.clip(1 - np.log1p(bsr) / np.log1p(max_b), 0, 1))


def _score_brand_registered(is_registered):
    return 1.0 if is_registered else 0.0


def _score_margin(price, cost_cny, weight_kg, site="UK"):
    from profit import calc_unit_profit, get_fba_fee, get_commission_rate
    if not price or price <= 0:
        return 0.3
    np_result = calc_unit_profit(price, cost_cny or 0, weight_kg, None, None, site)
    if not np_result:
        return 0.3
    margin = np_result['margin_pct'] / 100
    return float(np.clip(margin / 0.40, 0, 1))


def _score_size_weight(weight_kg, volume_cm3):
    score = 1.0
    if weight_kg:
        score *= np.clip(1 - weight_kg / 10, 0.3, 1)
    if volume_cm3:
        score *= np.clip(1 - volume_cm3 / 50000, 0.3, 1)
    return float(score)


def _score_fba(is_fba):
    return 1.0 if is_fba else 0.4


def compute_scores(products, user_name="default", category="all"):
    """Compute machine scores for a list of products using current weights."""
    weights = get_active_weights(user_name, category)
    if not weights:
        weights = {k: v['weight'] for k, v in FEATURE_DEFS.items()}

    all_prices = [p.get('price') for p in products if p.get('price')]
    all_bsrs = [p.get('bsr') for p in products if p.get('bsr')]
    all_counts = [p.get('review_count') for p in products if p.get('review_count')]

    scored = []
    for p in products:
        features = {}
        features['price'] = _score_price(p.get('price'), all_prices)
        features['rating'] = _score_rating(p.get('rating'))
        features['review_count'] = _score_review_count(p.get('review_count'), all_counts)
        features['bsr_rank'] = _score_bsr(p.get('bsr'), all_bsrs)
        features['brand_registered'] = _score_brand_registered(p.get('wipo_registered'))
        features['margin'] = _score_margin(p.get('price'), p.get('_cost_cny'), p.get('weight_kg'), p.get('site', 'UK'))
        features['size_weight'] = _score_size_weight(p.get('weight_kg'), p.get('volume_cm3'))
        features['is_fba'] = _score_fba(p.get('is_fba'))

        total_score = 0
        total_weight = 0
        detail = {}
        for fname, fval in features.items():
            w = weights.get(fname, FEATURE_DEFS[fname]['weight'])
            total_score += fval * w
            total_weight += w
            detail[fname] = {'value': round(fval, 3), 'weight': w}

        final_score = round(total_score / total_weight * 100, 1) if total_weight > 0 else 0
        p['machine_score'] = final_score
        p['score_detail'] = detail
        scored.append(p)

    scored.sort(key=lambda x: x['machine_score'], reverse=True)
    return scored


def get_active_weights(user_name="default", category="all"):
    db = get_db()
    row = db.execute(
        'SELECT weights_json FROM scoring_weights WHERE user_name=? AND category=? AND is_active=1 ORDER BY version DESC LIMIT 1',
        (user_name, category)
    ).fetchone()
    db.close()
    if row:
        return json.loads(row['weights_json'])
    return None


def update_weights_from_selections(user_name="default", category="all", learning_rate=0.1):
    """Learn weights from human selection history."""
    db = get_db()
    selections = db.execute(
        'SELECT asin, site, selected FROM human_selections WHERE user_name=? ORDER BY snapshot_date DESC LIMIT 500',
        (user_name,)
    ).fetchall()

    if not selections:
        db.close()
        return None

    selected_asins = set()
    rejected_asins = set()
    for s in selections:
        if s['selected']:
            selected_asins.add((s['asin'], s['site']))
        else:
            rejected_asins.add((s['asin'], s['site']))

    weights = get_active_weights(user_name, category)
    if not weights:
        weights = {k: v['weight'] for k, v in FEATURE_DEFS.items()}

    products = _load_products_for_training(list(selected_asins) + list(rejected_asins))
    if len(products) < 10:
        db.close()
        return weights

    scored = compute_scores(products, user_name, category)

    adjustments = {k: 0.0 for k in weights}
    count = 0
    for p in scored:
        if not p.get('score_detail'):
            continue
        asin_key = (p['asin'], p['site'])
        is_selected = asin_key in selected_asins

        for fname, detail in p['score_detail'].items():
            if is_selected and detail['value'] < 0.5:
                adjustments[fname] += learning_rate
            elif is_selected and detail['value'] >= 0.7:
                adjustments[fname] += learning_rate * 0.5
            elif not is_selected and detail['value'] > 0.7:
                adjustments[fname] -= learning_rate
        count += 1

    if count == 0:
        db.close()
        return weights

    new_weights = {}
    for k, w in weights.items():
        adj = adjustments.get(k, 0) / count
        new_weights[k] = round(max(0.01, min(0.50, w + adj)), 4)

    total_w = sum(new_weights.values())
    new_weights = {k: round(v / total_w, 4) for k, v in new_weights.items()}

    current_version = db.execute(
        'SELECT MAX(version) as v FROM scoring_weights WHERE user_name=? AND category=?',
        (user_name, category)
    ).fetchone()
    next_version = (current_version['v'] or 0) + 1

    db.execute(
        'UPDATE scoring_weights SET is_active=0 WHERE user_name=? AND category=?',
        (user_name, category)
    )
    db.execute(
        'INSERT INTO scoring_weights (user_name, category, version, weights_json, is_active, created_at) VALUES (?,?,?,?,1,?)',
        (user_name, category, next_version, json.dumps(new_weights), time.time())
    )
    db.commit()
    db.close()

    return new_weights


def _load_products_for_training(asin_site_pairs):
    db = get_db()
    products = []
    for asin, site in asin_site_pairs:
        row = db.execute(
            'SELECT * FROM products WHERE asin=? AND site=?',
            (asin, site)
        ).fetchone()
        if row:
            products.append(dict(row))
    db.close()
    return products


def record_human_selection(user_name, asin, site, selected, modified_fields=None):
    db = get_db()
    today = time.strftime('%Y-%m-%d')
    db.execute(
        'INSERT OR REPLACE INTO human_selections (user_name, asin, site, selected, modified_fields, snapshot_date) VALUES (?,?,?,?,?,?)',
        (user_name, asin, site, int(selected),
         json.dumps(modified_fields or {}), today)
    )
    db.commit()
    db.close()


def list_weight_versions(user_name="default", category="all"):
    db = get_db()
    rows = db.execute(
        'SELECT version, weights_json, is_active, created_at FROM scoring_weights WHERE user_name=? AND category=? ORDER BY version DESC',
        (user_name, category)
    ).fetchall()
    db.close()
    return [dict(r) for r in rows]


def rollback_weight(version, user_name="default", category="all"):
    db = get_db()
    db.execute(
        'UPDATE scoring_weights SET is_active=0 WHERE user_name=? AND category=?',
        (user_name, category)
    )
    db.execute(
        'UPDATE scoring_weights SET is_active=1 WHERE user_name=? AND category=? AND version=?',
        (user_name, category, version)
    )
    db.commit()
    db.close()
