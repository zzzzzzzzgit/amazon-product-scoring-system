import json
import time
from config import SITES, COMMISSION_RATES, FBA_SIZE_TIERS


def get_commission_rate(category_path):
    if not category_path:
        return COMMISSION_RATES['default']
    for cat_name, rate in COMMISSION_RATES.items():
        if cat_name.lower() in category_path.lower():
            return rate
    return COMMISSION_RATES['default']


def get_fba_fee(weight_kg, dimensions_json):
    if not dimensions_json:
        return FBA_SIZE_TIERS['large_standard']['fee']

    try:
        dims = json.loads(dimensions_json) if isinstance(dimensions_json, str) else dimensions_json
    except (json.JSONDecodeError, TypeError):
        return FBA_SIZE_TIERS['large_standard']['fee']

    l = dims.get('length_cm', 100) or 100
    w = dims.get('width_cm', 100) or 100
    h = dims.get('height_cm', 100) or 100
    wt = weight_kg or 1.0

    longest = max(l, w, h)
    median = sorted([l, w, h])[1]
    shortest = min(l, w, h)
    girth = 2 * (median + shortest)
    length_girth = longest + girth

    if longest <= 35 and median <= 25 and shortest <= 5 and wt <= 1.0:
        return FBA_SIZE_TIERS['small_standard']['fee']
    elif longest <= 45 and median <= 35 and shortest <= 20 and wt <= 9.0:
        return FBA_SIZE_TIERS['large_standard']['fee']
    else:
        weight_fee = 0.50 * max(0, wt - 1.0)
        size_fee = 0.50 * max(0, length_girth - 100)
        return FBA_SIZE_TIERS['oversize']['fee'] + weight_fee + size_fee


def get_vat_rate(site):
    return SITES.get(site, {}).get('vat', 0.20)


def calc_unit_profit(price, cost, weight_kg, dimensions, category_path, site="UK",
                     freight_per_unit=0, ad_spend_per_unit=0,
                     return_rate=0.03, storage_per_unit=0):
    """Calculate landed net profit per unit."""
    if not price or price <= 0:
        return None

    commission = price * get_commission_rate(category_path)
    fba_fee = get_fba_fee(weight_kg, dimensions)
    vat = price * get_vat_rate(site)
    return_loss = price * return_rate

    revenue_after_fees = price - commission - fba_fee - vat - return_loss
    total_cost = (cost or 0) + freight_per_unit + ad_spend_per_unit + storage_per_unit
    net_profit = revenue_after_fees - total_cost

    return {
        'price': price,
        'cost': cost or 0,
        'commission': round(commission, 2),
        'fba_fee': round(fba_fee, 2),
        'vat': round(vat, 2),
        'return_loss': round(return_loss, 2),
        'freight_per_unit': freight_per_unit,
        'ad_spend_per_unit': ad_spend_per_unit,
        'storage_per_unit': storage_per_unit,
        'net_profit': round(net_profit, 2),
        'margin_pct': round(net_profit / price * 100, 1) if price > 0 else 0,
    }


def calc_roi(net_profit_per_unit, quantity, total_procurement_cost, total_freight_cost):
    """ROI = (NP * Q) / (procurement + freight)."""
    capital = total_procurement_cost + total_freight_cost
    if capital <= 0:
        return None
    return round((net_profit_per_unit * quantity) / capital * 100, 1)


def calc_turnover_days(payment_date, payback_date):
    """Full cycle turnover days from payment to full payback."""
    try:
        d0 = _parse_date(payment_date)
        d1 = _parse_date(payback_date)
        return (d1 - d0).days
    except Exception:
        return None


def calc_ito(turnover_days):
    """Annual inventory turnover = 365 / T."""
    if not turnover_days or turnover_days <= 0:
        return None
    return round(365 / turnover_days, 2)


def _parse_date(d):
    if isinstance(d, (int, float)):
        return __import__('datetime').datetime.fromtimestamp(d)
    if isinstance(d, str):
        for fmt in ['%Y-%m-%d', '%Y/%m/%d', '%d/%m/%Y']:
            try:
                return __import__('datetime').datetime.strptime(d, fmt)
            except ValueError:
                pass
    return d


def calc_full_metrics(product, cost=None, quantity=None, procurement_cost=None,
                      freight_cost=None, payment_date=None, payback_date=None):
    """Calculate full financial metrics for a single ASIN batch."""
    np_result = calc_unit_profit(
        price=product.get('price'),
        cost=cost or 0,
        weight_kg=product.get('weight_kg'),
        dimensions=product.get('dimensions'),
        category_path=product.get('category_path'),
        site=product.get('site', 'UK'),
    )

    if not np_result:
        return None

    qty = quantity or 1
    proc_cost = procurement_cost or (cost or 0) * qty
    frt_cost = freight_cost or 0
    roi = calc_roi(np_result['net_profit'], qty, proc_cost, frt_cost)
    t_days = calc_turnover_days(payment_date, payback_date)
    ito = calc_ito(t_days)

    return {
        **np_result,
        'quantity': qty,
        'total_capital': proc_cost + frt_cost,
        'roi_pct': roi,
        'turnover_days': t_days,
        'ito': ito,
        'total_net_profit': round(np_result['net_profit'] * qty, 2),
    }


# ── Five-dimension comparison (indicators doc section 3) ──

def compare_single_item_trend(current_metrics, previous_metrics):
    """Dimension 1: Single-item longitudinal comparison (环比/同比)."""
    if not current_metrics or not previous_metrics:
        return {}
    return {
        'np_qoq': _ratio(current_metrics.get('net_profit'), previous_metrics.get('net_profit')),
        'roi_qoq': _ratio(current_metrics.get('roi_pct'), previous_metrics.get('roi_pct')),
        'turnover_qoq': _ratio(current_metrics.get('turnover_days'), previous_metrics.get('turnover_days')),
    }


def compare_internal(items):
    """Dimension 2: Internal horizontal comparison (same operator, multiple ASINs)."""
    if not items or len(items) < 2:
        return {}
    avg_roi = sum(i.get('roi_pct', 0) or 0 for i in items) / len(items)
    avg_np = sum(i.get('net_profit', 0) or 0 for i in items) / len(items)
    avg_turnover = sum(i.get('turnover_days', 0) or 0 for i in items) / len(items)

    comparisons = []
    for i in items:
        comparisons.append({
            'asin': i.get('asin'),
            'efficiency_ratio': _ratio(i.get('roi_pct'), avg_roi),
            'profit_contribution_ratio': _ratio(i.get('net_profit'), avg_np),
            'turnover_efficiency_ratio': _ratio(avg_turnover, i.get('turnover_days')),
        })
    return comparisons


def compare_cross_operator(operators_data):
    """Dimension 3: Cross-operator comparison."""
    if not operators_data:
        return {}
    avg_roi = sum(o.get('avg_roi', 0) or 0 for o in operators_data) / len(operators_data)
    avg_np = sum(o.get('total_np', 0) or 0 for o in operators_data) / len(operators_data)

    results = []
    for o in operators_data:
        results.append({
            'operator': o.get('name'),
            'efficiency_ratio': _ratio(o.get('avg_roi'), avg_roi),
            'profit_contribution_ratio': _ratio(o.get('total_np'), avg_np),
            'capital_efficiency': o.get('np_per_10k_capital'),
        })
    return results


def compare_annual_rolling(cumulative, annual_target):
    """Dimension 4: Annual rolling comparison."""
    return {
        'target_completion_rate': _ratio(cumulative.get('total_np'), annual_target.get('total_np')),
        'cumulative_roic': cumulative.get('cumulative_roic'),
        'cumulative_np': cumulative.get('total_np'),
        'cumulative_ito': cumulative.get('cumulative_ito'),
    }


def compare_hierarchy(asins, operators, team_avg):
    """Dimension 5: Hierarchical comparison at same timepoint."""
    return {
        'asin_vs_operator': [
            {
                'asin': a.get('asin'),
                'roic_ratio': _ratio(a.get('roic'), a.get('operator_avg_roic')),
                'np_share': _ratio(a.get('np'), a.get('operator_total_np')),
            }
            for a in asins
        ],
        'operator_vs_team': [
            {
                'operator': o.get('name'),
                'roic_ratio': _ratio(o.get('avg_roic'), team_avg.get('roic')),
                'np_ratio': _ratio(o.get('total_np'), team_avg.get('total_np')),
            }
            for o in operators
        ],
    }


def _ratio(a, b):
    if not a or not b:
        return None
    return round(a / b, 4)
