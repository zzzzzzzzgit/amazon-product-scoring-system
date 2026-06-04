import time
import json
import os
from models import get_db
from config import SNAPSHOT_DIR


def take_snapshot(asin, site, bsr=None, price=None, rating=None, review_count=None):
    db = get_db()
    db.execute(
        'INSERT INTO bsr_snapshots (asin, site, bsr, price, rating, review_count, snapshot_at) VALUES (?,?,?,?,?,?,?)',
        (asin, site, bsr, price, rating, review_count, time.time())
    )
    db.commit()
    db.close()


def take_batch_snapshots(products):
    now = time.time()
    db = get_db()
    for p in products:
        db.execute(
            'INSERT INTO bsr_snapshots (asin, site, bsr, price, rating, review_count, snapshot_at) VALUES (?,?,?,?,?,?,?)',
            (p.get('asin'), p.get('site'), p.get('bsr'), p.get('price'),
             p.get('rating'), p.get('review_count'), now)
        )
    db.commit()
    db.close()


def get_history(asin, site, days=30):
    db = get_db()
    cutoff = time.time() - days * 24 * 3600
    rows = db.execute(
        'SELECT * FROM bsr_snapshots WHERE asin=? AND site=? AND snapshot_at >= ? ORDER BY snapshot_at DESC',
        (asin, site, cutoff)
    ).fetchall()
    db.close()
    return [dict(r) for r in rows]


def get_trend(asin, site, metric='bsr', days=30):
    rows = get_history(asin, site, days)
    if not rows:
        return []

    trend = []
    for r in rows:
        trend.append({
            'timestamp': r['snapshot_at'],
            'value': r.get(metric),
            'date': time.strftime('%Y-%m-%d %H:%M', time.localtime(r['snapshot_at']))
        })
    trend.sort(key=lambda x: x['timestamp'])
    return trend


def export_history_excel(asins, site="UK", output_path=None):
    import openpyxl

    if not output_path:
        output_path = os.path.join(SNAPSHOT_DIR, f'history_{time.strftime("%Y%m%d_%H%M%S")}.xlsx')

    wb = openpyxl.Workbook()

    for asin in asins:
        ws = wb.create_sheet(title=asin[:31])
        rows = get_history(asin, site)

        headers = ['Date', 'BSR', 'Price', 'Rating', 'Reviews']
        ws.append(headers)

        for r in rows:
            ws.append([
                time.strftime('%Y-%m-%d %H:%M', time.localtime(r['snapshot_at'])),
                r['bsr'], r['price'], r['rating'], r['review_count']
            ])

    if 'Sheet' in wb.sheetnames:
        del wb['Sheet']

    wb.save(output_path)
    return output_path
