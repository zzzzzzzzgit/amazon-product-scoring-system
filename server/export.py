import json
import time
import os
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from config import EXPORT_DIR
from models import get_db
from bsr_model import batch_estimate
from scoring import compute_scores
from profit import calc_unit_profit


def export_products(products, filename=None, include_scores=True, include_profit=True):
    if not filename:
        filename = f'products_{time.strftime("%Y%m%d_%H%M%S")}.xlsx'
    filepath = os.path.join(EXPORT_DIR, filename)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = '商品数据'

    headers = [
        'ASIN', '标题', '链接', '图片', '品牌', '商标注册',
        '价格', '币种', '评分', '评论数', 'BSR排名', 'BSR类目',
        '尺寸', '重量(kg)', '体积(cm³)', '配送方式',
        '店铺名称', '是否官方店', '类目路径',
        '采集时间'
    ]

    if include_scores:
        headers.insert(-1, '机器评分')
    if include_profit:
        headers.extend(['预估净利润', '预估利润率%', 'FBA费', '佣金', 'VAT'])

    header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
    header_font = Font(color='FFFFFF', bold=True, size=11)
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )

    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center')
        cell.border = thin_border

    site_domains = {'UK': 'amazon.co.uk', 'DE': 'amazon.de', 'CA': 'amazon.ca', 'US': 'amazon.com', 'SA': 'amazon.sa'}

    for row_idx, p in enumerate(products, 2):
        site = p.get('site', 'UK')
        domain = site_domains.get(site, 'amazon.co.uk')
        asin = p.get('asin', '')
        product_url = f'https://www.{domain}/dp/{asin}'

        values = [
            asin,  # Will be replaced with hyperlink below
            p.get('title'),
            product_url,  # Full clickable URL
            p.get('image_url'),
            p.get('brand'),
            '是' if p.get('wipo_registered') else '否',
            p.get('price'),
            p.get('currency', 'GBP'),
            p.get('rating'),
            p.get('review_count'),
            p.get('bsr'),
            p.get('bsr_category'),
            p.get('dimensions'),
            p.get('weight_kg'),
            p.get('volume_cm3'),
            'FBA' if p.get('is_fba') else 'FBM',
            p.get('seller_name'),
            '是' if p.get('is_amazon_seller') else '否',
            p.get('category_path'),
            time.strftime('%Y-%m-%d %H:%M', time.localtime(p.get('scraped_at', time.time()))),
        ]
        if include_scores:
            values.insert(-1, p.get('machine_score', '-'))

        if include_profit:
            profit_info = p.get('_profit') or {}
            values.extend([
                profit_info.get('net_profit', '-'),
                profit_info.get('margin_pct', '-'),
                profit_info.get('fba_fee', '-'),
                profit_info.get('commission', '-'),
                profit_info.get('vat', '-'),
            ])

        for col, val in enumerate(values, 1):
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.border = thin_border
            # ASIN column (col 1): make it a clickable hyperlink
            if col == 1 and asin:
                cell.hyperlink = product_url
                cell.font = Font(color='0563C1', underline='single')
            # URL column (col 3): make clickable
            if col == 3 and product_url:
                cell.hyperlink = product_url
                cell.font = Font(color='0563C1', underline='single')
            if col == 5 and val and val != '否':
                cell.fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')

    for col in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(col)].width = 15

    ws.column_dimensions['B'].width = 50
    ws.column_dimensions['S'].width = 30

    ws.auto_filter.ref = f'A1:{get_column_letter(len(headers))}{len(products) + 1}'
    ws.freeze_panes = 'A2'

    wb.save(filepath)
    return filepath


def export_scored_products(products, user_name="default", cost_map=None):
    for p in products:
        if cost_map and p['asin'] in cost_map:
            p['_cost_cny'] = cost_map[p['asin']]

    scored = compute_scores(products, user_name)
    scored = batch_estimate(scored)

    for p in scored:
        p['_profit'] = calc_unit_profit(
            price=p.get('price'),
            cost=p.get('_cost_cny', 0),
            weight_kg=p.get('weight_kg'),
            dimensions=p.get('dimensions'),
            category_path=p.get('category_path'),
            site=p.get('site', 'UK'),
        )

    return scored
