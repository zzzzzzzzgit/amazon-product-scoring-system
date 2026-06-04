import math
import json
import time
from collections import defaultdict
import numpy as np
from scipy.optimize import curve_fit
from models import get_db


def _power_law(x, a, k):
    return a * np.power(x, -k)


def fit_category(category, site="UK"):
    """Fit BSR→sales power law for a category using anchor ASINs."""
    db = get_db()
    rows = db.execute(
        'SELECT asin, daily_sales, bsr FROM anchor_asins WHERE site=? AND category=? AND bsr IS NOT NULL',
        (site, category)
    ).fetchall()
    db.close()

    if len(rows) < 8:
        return None

    bsrs = np.array([r['bsr'] for r in rows], dtype=float)
    sales = np.array([r['daily_sales'] for r in rows], dtype=float)

    bsrs = np.maximum(bsrs, 1.0)
    sales = np.maximum(sales, 0.01)

    try:
        popt, pcov = curve_fit(_power_law, bsrs, sales, p0=[10000, 0.5], maxfev=10000)
        a, k = popt
        residuals = sales - _power_law(bsrs, a, k)
        ss_res = np.sum(residuals ** 2)
        ss_tot = np.sum((sales - np.mean(sales)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0

        return {
            'a': a, 'k': k,
            'r_squared': r_squared,
            'n_anchors': len(rows),
            'category': category,
            'site': site,
        }
    except Exception:
        return None


def estimate_sales(bsr, model):
    """Estimate daily sales from BSR using fitted model."""
    if not model or bsr is None or bsr <= 0:
        return None
    a, k = model['a'], model['k']
    estimated = a * (bsr ** -k)
    return max(estimated, 0)


def estimate_sales_with_confidence(bsr, model):
    """Estimate daily sales with confidence interval."""
    if not model or bsr is None or bsr <= 0:
        return None
    a, k = model['a'], model['k']
    estimated = a * (bsr ** -k)

    # Approximate confidence: ±15% for top, ±50% for long tail
    if bsr < 100:
        ci_pct = 0.15
    elif bsr < 1000:
        ci_pct = 0.25
    elif bsr < 10000:
        ci_pct = 0.35
    else:
        ci_pct = 0.50

    return {
        'daily_sales': round(estimated, 2),
        'monthly_sales': round(estimated * 30, 2),
        'confidence_low': round(estimated * (1 - ci_pct), 2),
        'confidence_high': round(estimated * (1 + ci_pct), 2),
        'confidence_pct': ci_pct,
        'model_r2': round(model.get('r_squared', 0), 3),
        'n_anchors': model['n_anchors'],
    }


def add_anchor(asin, site, daily_sales, bsr=None, category="default", source="manual"):
    db = get_db()
    db.execute(
        'INSERT OR REPLACE INTO anchor_asins (asin, site, category, daily_sales, bsr, source, created_at) VALUES (?,?,?,?,?,?,?)',
        (asin, site, category, daily_sales, bsr, source, time.time())
    )
    db.commit()
    db.close()


def get_model_for_asin(asin, site="UK"):
    db = get_db()
    product = db.execute(
        'SELECT bsr_category, bsr FROM products WHERE asin=? AND site=?',
        (asin, site)
    ).fetchone()
    db.close()

    if not product or not product['bsr_category']:
        return None, None

    category = product['bsr_category'].split('>')[0].strip()
    model = fit_category(category, site)
    return product['bsr'], model


def batch_estimate(products, site="UK"):
    """Estimate sales for a list of products. Builds model per category lazily."""
    model_cache = {}
    results = []
    categories_needing_model = set()

    for p in products:
        cat = (p.get('bsr_category', '') or '').split('>')[0].strip()
        if cat and cat not in model_cache:
            categories_needing_model.add(cat)

    for cat in categories_needing_model:
        model_cache[cat] = fit_category(cat, site)

    for p in products:
        cat = (p.get('bsr_category', '') or '').split('>')[0].strip()
        model = model_cache.get(cat)
        bsr = p.get('bsr')
        estimate = estimate_sales_with_confidence(bsr, model) if bsr and model else None
        p['sales_estimate'] = estimate
        results.append(p)

    return results
