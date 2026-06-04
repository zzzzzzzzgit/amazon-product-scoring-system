// Content script - extracts product data from Amazon pages
// Runs in the context of amazon.co.uk/.de/.ca/.com/.sa pages

function extractAsinFromUrl(url) {
    const m = url.match(/\/dp\/([A-Z0-9]{10})/);
    return m ? m[1] : null;
}

function extractCategoryProducts() {
    const products = [];
    const seen = new Set();

    // Strategy 1: data-asin attribute (standard search results)
    let cards = document.querySelectorAll('[data-asin]');
    console.log('[AmzExt] Strategy1 [data-asin]: found', cards.length, 'elements');

    // Strategy 2: search result cards via class
    if (cards.length === 0) {
        cards = document.querySelectorAll('.s-result-item, [data-component-type="s-search-result"], .sg-col-4-of-24');
        console.log('[AmzExt] Strategy2 .s-result-item: found', cards.length, 'elements');
    }

    // Strategy 3: any div containing an ASIN link
    if (cards.length === 0) {
        cards = document.querySelectorAll('div[cel_widget_id], .a-section.a-spacing-base');
        console.log('[AmzExt] Strategy3 cel_widget: found', cards.length, 'elements');
    }

    // Fallback: extract ASINs directly from all links on page
    if (cards.length === 0) {
        console.log('[AmzExt] Fallback: extracting ASINs from all dp links');
        const allLinks = document.querySelectorAll('a[href*="/dp/"]');
        const asinSet = new Set();
        allLinks.forEach(a => {
            const m = a.href.match(/\/dp\/([A-Z0-9]{10})/);
            if (m && !m[1].startsWith('B0')) return; // skip non-standard
            if (m) asinSet.add(m[1]);
        });
        console.log('[AmzExt] Fallback: found', asinSet.size, 'unique ASINs');

        asinSet.forEach(asin => {
            products.push({ asin });
        });
        return products;
    }

    cards.forEach(card => {
        // Try to find ASIN from data-asin or from links inside
        let asin = card.getAttribute('data-asin') || card.getAttribute('data-csa-c-item-id');
        if (!asin || asin === 'null' || asin.length < 10) {
            // Try to extract from a link inside the card
            const link = card.querySelector('a[href*="/dp/"]');
            if (link) {
                const m = link.href.match(/\/dp\/([A-Z0-9]{10})/);
                if (m) asin = m[1];
            }
        }
        if (!asin || asin === 'null' || asin.length < 10 || seen.has(asin)) return;
        seen.add(asin);

        const product = { asin: asin };

        // Title
        const titleEl = card.querySelector('h2 a span') || card.querySelector('h2 span');
        if (titleEl) product.title = titleEl.textContent.trim();

        // Link
        const linkEl = card.querySelector('h2 a') || card.querySelector('a.a-link-normal[href*="/dp/"]');
        if (linkEl) {
            const href = linkEl.getAttribute('href');
            product.url = href.startsWith('/') ? href : '/' + href.split('amazon.')[1]?.split('/').slice(1).join('/') || href;
        } else {
            product.url = '/dp/' + asin;
        }

        // Image
        const imgEl = card.querySelector('img.s-image') || card.querySelector('img');
        if (imgEl) product.image_url = imgEl.getAttribute('src');

        // Rating
        const ratingEl = card.querySelector('.a-icon-alt') || card.querySelector('[class*="rating"]');
        if (ratingEl) {
            const ratingText = ratingEl.textContent || ratingEl.getAttribute('aria-label') || '';
            const m = ratingText.match(/(\d+\.?\d*)/);
            if (m) product.rating = parseFloat(m[1]);
        }

        // Review count
        const reviewEl = card.querySelector('[class*="s-css-selector"] span[aria-label]') ||
                         card.querySelector('span.a-size-base');
        if (reviewEl) {
            const reviewText = reviewEl.textContent.replace(/,/g, '');
            const m = reviewText.match(/(\d[\d,]*)/);
            if (m) product.review_count = parseInt(m[1].replace(/,/g, ''));
        }

        // Price
        const priceWhole = card.querySelector('.a-price-whole');
        const priceFraction = card.querySelector('.a-price-fraction');
        const priceSymbol = card.querySelector('.a-price-symbol');
        if (priceWhole) {
            let priceStr = priceWhole.textContent.replace(/[^\d.]/g, '');
            if (priceFraction) priceStr += '.' + priceFraction.textContent.replace(/[^\d]/g, '');
            product.price = parseFloat(priceStr);
            if (priceSymbol) product.currency = priceSymbol.textContent.trim();
        }

        // BSR (usually not on listing page, but try)
        const bsrEl = card.querySelector('[class*="s-css-selector"]');
        // BSR is typically only on detail page

        // Brand (sometimes on listing page)
        const brandEl = card.querySelector('.a-row.a-size-base.a-color-secondary');
        if (brandEl) {
            const brandText = brandEl.textContent.trim();
            // Usually "Brand: SomeBrand"
            const colonIdx = brandText.indexOf(':');
            if (colonIdx > 0) {
                product.brand = brandText.substring(colonIdx + 1).trim();
            }
        }

        products.push(product);
    });

    return products;
}

function extractProductDetail() {
    const product = {};
    product.asin = extractAsinFromUrl(window.location.href);

    // Title
    const titleEl = document.getElementById('productTitle');
    if (titleEl) product.title = titleEl.textContent.trim();

    // Price
    const priceEl = document.querySelector('.a-price .a-offscreen') ||
                    document.querySelector('#priceblock_ourprice') ||
                    document.querySelector('#priceblock_dealprice') ||
                    document.querySelector('.a-price-whole');
    if (priceEl) {
        product.price = parseFloat(priceEl.textContent.replace(/[^\d.]/g, '')) || undefined;
    }
    const symbolEl = document.querySelector('.a-price-symbol');
    if (symbolEl) product.currency = symbolEl.textContent.trim();

    // Rating
    const ratingEl = document.querySelector('#acrPopover') ||
                     document.querySelector('[data-hook="rating-out-of-text"]') ||
                     document.querySelector('.a-icon-alt');
    if (ratingEl) {
        const m = (ratingEl.getAttribute('title') || ratingEl.textContent || '').match(/(\d+\.?\d*)/);
        if (m) product.rating = parseFloat(m[1]);
    }

    // Review count
    const reviewEl = document.getElementById('acrCustomerReviewText');
    if (reviewEl) {
        const m = reviewEl.textContent.match(/(\d[\d,]*)/);
        if (m) product.review_count = parseInt(m[1].replace(/,/g, ''));
    }

    // Brand
    const brandEl = document.getElementById('bylineInfo');
    if (brandEl) {
        product.brand = brandEl.textContent.replace(/Visit the|Store|Brand:/gi, '').trim();
    }

    // Seller
    const sellerEl = document.getElementById('sellerProfileTriggerId');
    if (sellerEl) {
        product.seller_name = sellerEl.textContent.trim();
        product.is_amazon_seller = /amazon/i.test(product.seller_name) ? 1 : 0;
    }

    // FBA
    const fbaEl = document.querySelector('#fulfillerInfoFeature_feature_div');
    if (fbaEl) {
        product.is_fba = /amazon/i.test(fbaEl.textContent) ? 1 : 0;
    }

    // Bullet points
    const bullets = document.querySelectorAll('#feature-bullets .a-list-item');
    if (bullets.length) {
        product.bullet_points = JSON.stringify(
            Array.from(bullets).map(b => b.textContent.trim()).filter(Boolean)
        );
    }

    // Category breadcrumb
    const catEls = document.querySelectorAll('#wayfinding-breadcrumbs_feature_div li a, .a-breadcrumb a');
    if (catEls.length) {
        product.category_path = Array.from(catEls).map(a => a.textContent.trim()).join(' > ');
    }

    // ── TEXT SCANNING for BSR, dimensions, weight ──
    // Scan body text for all detail fields, works regardless of DOM structure changes
    const bodyText = document.body.innerText || '';

    // BSR: match "#1,234 in Category Name" or "#123 in Sub > Cat"
    let bsrM = bodyText.match(/#([\d,]+)\s+in\s+(.+?)(?:\n|$)/m);
    if (!bsrM) bsrM = bodyText.match(/Best Sellers Rank[:\s]*#?([\d,]+)\s+in\s+(.+?)(?:\n|$)/im);
    if (bsrM) {
        product.bsr = parseInt(bsrM[1].replace(/,/g, ''));
        product.bsr_category = bsrM[2].trim();
    }

    // Dimensions: match "12.5 x 8.3 x 2.1 cm" or "10 x 5 x 3 inches"
    const dimM = bodyText.match(/(\d+\.?\d*)\s*[x×]\s*(\d+\.?\d*)\s*[x×]\s*(\d+\.?\d*)\s*(cm|mm|inch(?:es)?)/i);
    if (dimM) {
        let l = parseFloat(dimM[1]), w = parseFloat(dimM[2]), h = parseFloat(dimM[3]);
        const unit = dimM[4].toLowerCase();
        if (unit === 'mm') { l /= 10; w /= 10; h /= 10; }
        if (unit.startsWith('inch')) { l *= 2.54; w *= 2.54; h *= 2.54; }
        product.dimensions = JSON.stringify({ length_cm: parseFloat(l.toFixed(1)), width_cm: parseFloat(w.toFixed(1)), height_cm: parseFloat(h.toFixed(1)) });
        product.volume_cm3 = parseFloat((l * w * h).toFixed(1));
    }

    // Weight: match "500 g" or "2.3 kg" or "1.5 pounds"
    const wtM = bodyText.match(/(\d+\.?\d*)\s*(kg|g|pound|lbs?)\b/i);
    if (wtM) {
        let wt = parseFloat(wtM[1]);
        const unit = wtM[2].toLowerCase();
        if (unit === 'g') wt /= 1000;
        if (unit.startsWith('pound') || unit.startsWith('lb')) wt *= 0.4536;
        product.weight_kg = parseFloat(wt.toFixed(2));
    }

    return product;
}

function extractCurrentPageType() {
    const url = window.location.href;
    if (url.includes('/dp/') || url.includes('/product/')) return 'product';
    if (url.includes('/s?') || url.includes('/b/') || url.includes('/s?')) return 'category';
    return 'other';
}

// Listen for messages from popup
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request.action === 'getPageInfo') {
        sendResponse({
            url: window.location.href,
            pageType: extractCurrentPageType(),
            productCount: document.querySelectorAll('[data-asin]').length,
        });
    }

    if (request.action === 'scrapeCategory') {
        const t0 = performance.now();
        const products = extractCategoryProducts();
        const elapsed = Math.round(performance.now() - t0);
        console.log('[AmzExt] scrapeCategory: extracted', products.length, 'products in', elapsed, 'ms');
        sendResponse({
            products: products,
            count: products.length,
            url: window.location.href,
            debug: {
                elapsed_ms: elapsed,
                pageTitle: document.title,
                bodyChildren: document.body ? document.body.children.length : 0,
                hasDataAsin: document.querySelectorAll('[data-asin]').length,
                hasResultItems: document.querySelectorAll('.s-result-item').length,
            }
        });
    }

    if (request.action === 'scrapeDetail') {
        const product = extractProductDetail();
        console.log('[AmzExt] scrapeDetail result:', product);
        console.log('[AmzExt] page URL:', window.location.href);
        console.log('[AmzExt] has productTitle:', !!document.getElementById('productTitle'));
        console.log('[AmzExt] has priceEl:', !!document.querySelector('.a-price'));
        console.log('[AmzExt] has BSR tr:', !!document.querySelector('#productDetails_detailBullets_sections1'));
        sendResponse({ product: product, url: window.location.href });
    }

    return true;
});
