const API_BASE = 'http://127.0.0.1:5000/api';

let currentProducts = [];

document.addEventListener('DOMContentLoaded', () => {
    checkServer();
    loadStats();
    setupModeSwitch();
    setupButtons();
    autoFillFromActiveTab();
});

function setupModeSwitch() {
    const mode = document.getElementById('mode');
    mode.addEventListener('change', () => {
        const isFission = mode.value === 'fission' || mode.value === 'detail';
        document.getElementById('cat-section').style.display = mode.value === 'category' ? 'block' : 'none';
        document.getElementById('asin-section').style.display = isFission ? 'block' : 'none';
    });
}

function setupButtons() {
    document.getElementById('btn-start').addEventListener('click', startScraping);
    document.getElementById('btn-export').addEventListener('click', exportData);
    document.getElementById('btn-score').addEventListener('click', runScoring);
    document.getElementById('btn-daily').addEventListener('click', runDaily);
}

async function autoFillFromActiveTab() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.url?.includes('amazon')) return;

    document.getElementById('category-url').value = tab.url;

    const domainMap = { 'amazon.co.uk': 'UK', 'amazon.de': 'DE', 'amazon.ca': 'CA', 'amazon.com': 'US', 'amazon.sa': 'SA' };
    for (const [domain, site] of Object.entries(domainMap)) {
        if (tab.url.includes(domain)) {
            document.getElementById('site').value = site;
            break;
        }
    }

    // Detect which mode is appropriate
    const info = await sendToContent({ action: 'getPageInfo' });
    if (info?.pageType === 'category') {
        document.getElementById('mode').value = 'category';
        document.getElementById('cat-section').style.display = 'block';
        document.getElementById('asin-section').style.display = 'none';
    } else if (info?.pageType === 'product') {
        document.getElementById('mode').value = 'detail';
        document.getElementById('cat-section').style.display = 'none';
        document.getElementById('asin-section').style.display = 'block';
        const asinMatch = tab.url.match(/\/dp\/([A-Z0-9]{10})/);
        if (asinMatch) document.getElementById('seed-asin').value = asinMatch[1];
    }
}

async function sendToContent(msg) {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab) return null;
    try {
        const response = await chrome.tabs.sendMessage(tab.id, msg);
        return response;
    } catch (e) {
        return null;
    }
}

async function checkServer() {
    try {
        const resp = await fetch(`${API_BASE}/stats`);
        if (resp.ok) {
            document.getElementById('server-status').className = 'status-up';
            document.getElementById('server-text').textContent = '服务端已连接';
        } else throw new Error();
    } catch (e) {
        document.getElementById('server-status').className = 'status-down';
        document.getElementById('server-text').textContent = '服务端未连接 - 请双击 run_server.bat';
    }
}

async function loadStats() {
    try {
        const resp = await fetch(`${API_BASE}/stats`);
        const data = await resp.json();
        document.getElementById('stat-products').textContent = data.total_products;
        document.getElementById('stat-anchors').textContent = data.total_anchors;
    } catch (e) {}
}

function setStatus(msg, type = 'info') {
    const el = document.getElementById('status');
    el.textContent = msg;
    el.className = type;
    el.style.display = 'block';
}

async function startScraping() {
    const mode = document.getElementById('mode').value;
    const site = document.getElementById('site').value;
    const btn = document.getElementById('btn-start');
    btn.disabled = true;

    setStatus('正在从页面提取数据...', 'info');

    try {
        let products = [];

        if (mode === 'category') {
            // Scrape from current category page via content script
            const result = await sendToContent({ action: 'scrapeCategory' });
            console.log('[Popup] scrapeCategory result:', result);
            if (!result || !result.products || result.products.length === 0) {
                const debugInfo = result?.debug ? JSON.stringify(result.debug) : 'no debug';
                setStatus(`提取失败：0个商品。调试信息: ${debugInfo}`, 'error');
                btn.disabled = false;
                return;
            }
            products = result.products;
            setStatus(`页面提取了 ${products.length} 个商品，正在上传到服务端...`, 'info');
        } else if (mode === 'detail') {
            // Scrape single product detail via content script
            const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
            let pingOk = false;
            try {
                const ping = await chrome.tabs.sendMessage(tab.id, { action: 'getPageInfo' });
                pingOk = !!ping;
            } catch (pingErr) {
                console.log('[Popup] Ping failed:', pingErr.message);
            }
            if (!pingOk) {
                setStatus('内容脚本未注入！请F5刷新当前页面后重试', 'error');
                btn.disabled = false;
                return;
            }
            const result = await sendToContent({ action: 'scrapeDetail' });
            if (!result || !result.product || !result.product.asin) {
                setStatus('提取失败：请确认当前页面是亚马逊商品详情页', 'error');
                btn.disabled = false;
                return;
            }
            products = [result.product];
            setStatus('提取了1个商品详情，正在上传到服务端...', 'info');
        } else if (mode === 'fission') {
            // Fission mode still uses server (complex multi-page logic)
            setStatus('跟卖裂变需要通过服务端代理，正在请求...', 'info');
            const asin = document.getElementById('seed-asin').value;
            if (!asin) { setStatus('请输入种子ASIN', 'error'); btn.disabled = false; return; }

            const resp = await fetch(`${API_BASE}/spider_fission`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ asin, site, max_products: 50, depth: 1 }),
            });
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            const data = await resp.json();
            products = data.products || [];
        }

        if (products.length === 0) {
            setStatus('未提取到任何商品，请确认页面已加载完整', 'error');
            btn.disabled = false;
            return;
        }

        // Add site info to all products
        products.forEach(p => { p.site = site; p.scraped_at = Date.now() / 1000; });

        // Send products to server for storage
        const saveResp = await fetch(`${API_BASE}/products/batch`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ products }),
        });
        if (!saveResp.ok) throw new Error(`Server error ${saveResp.status}`);

        // Get enriched products back (with scores and profit)
        const enrichedResp = await fetch(`${API_BASE}/scoring/compute`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ products }),
        });
        if (enrichedResp.ok) {
            const enriched = await enrichedResp.json();
            currentProducts = enriched.products || products;
        } else {
            currentProducts = products;
        }

        renderResults(currentProducts);
        setStatus(`✓ 采集完成：${currentProducts.length} 个商品`, 'success');
        loadStats();
    } catch (e) {
        setStatus(`失败: ${e.message}`, 'error');
    } finally {
        btn.disabled = false;
    }
}

function renderResults(products) {
    const container = document.getElementById('results');
    if (!products || products.length === 0) {
        container.innerHTML = '<div style="text-align:center;padding:20px;color:#aaa;">无数据</div>';
        return;
    }

    let html = '<table><thead><tr><th>ASIN</th><th>标题</th><th>价格</th><th>评分</th><th>机器分</th></tr></thead><tbody>';
    for (const p of products.slice(0, 100)) {
        const scoreClass = p.machine_score >= 80 ? 'score-high' : (p.machine_score >= 50 ? 'score-mid' : 'score-low');
        const score = p.machine_score ? `<span class="${scoreClass}">${p.machine_score}</span>` : '-';
        const siteDomains = { UK: 'amazon.co.uk', DE: 'amazon.de', CA: 'amazon.ca', US: 'amazon.com', SA: 'amazon.sa' };
        const domain = siteDomains[p.site] || 'amazon.co.uk';
        html += `<tr>
            <td><span class="asin-link" data-url="https://www.${domain}/dp/${p.asin}" style="color:#1565c0;font-size:11px;cursor:pointer;text-decoration:underline;">${p.asin}</span></td>
            <td style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escHtml(p.title||'')}">${p.title || '-'}</td>
            <td>${p.price ? (p.currency||'') + p.price : '-'}</td>
            <td>${p.rating ? '⭐' + p.rating : '-'}</td>
            <td>${score}</td>
        </tr>`;
    }
    html += '</tbody></table>';
    if (products.length > 100) {
        html += `<div style="text-align:center;padding:8px;color:#888;">显示前100条，共${products.length}条</div>`;
    }
    container.innerHTML = html;

    // Make ASIN links clickable (open in new tab)
    container.querySelectorAll('.asin-link').forEach(el => {
        el.addEventListener('click', (e) => {
            e.preventDefault();
            chrome.tabs.create({ url: el.dataset.url });
        });
    });
}

function escHtml(s) { return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }

async function exportData() {
    if (currentProducts.length === 0) {
        setStatus('请先采集数据', 'info');
        return;
    }
    setStatus('导出中...', 'info');
    try {
        const resp = await fetch(`${API_BASE}/export/products`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ products: currentProducts }),
        });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `products_${new Date().toISOString().slice(0,10)}.xlsx`;
        a.click();
        URL.revokeObjectURL(url);
        setStatus('Excel已下载', 'success');
    } catch (e) {
        setStatus(`导出失败: ${e.message}`, 'error');
    }
}

async function runScoring() {
    if (currentProducts.length === 0) {
        setStatus('请先采集数据', 'info');
        return;
    }
    setStatus('计算评分中...', 'info');
    try {
        const resp = await fetch(`${API_BASE}/scoring/compute`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ products: currentProducts }),
        });
        const data = await resp.json();
        currentProducts = data.products;
        renderResults(currentProducts);
        setStatus(`评分完成，最高分: ${currentProducts[0]?.machine_score || 0}`, 'success');
    } catch (e) {
        setStatus(`评分失败: ${e.message}`, 'error');
    }
}

async function runDaily() {
    setStatus('执行每日任务...', 'info');
    try {
        const resp = await fetch(`${API_BASE}/run_daily`, { method: 'POST' });
        if (resp.ok) {
            setStatus('每日快照已完成', 'success');
            loadStats();
        }
    } catch (e) {
        setStatus(`快照失败: ${e.message}`, 'error');
    }
}
