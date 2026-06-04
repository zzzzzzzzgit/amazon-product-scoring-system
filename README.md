# Amazon Follow-Selling Product Research System

亚马逊跟卖选品智能评分系统 — Chrome 插件 + Flask 后端。

![Demo](demo.gif)

## 功能概览

| 模块 | 状态 | 说明 |
|---|---|---|
| 商品数据采集 | Chrome 插件 | 类目扫描、详情提取、跟卖裂变搜索、WIPO 商标查询 |
| 智能选品评分 | 8 维特征 | 加权打分 + 权重自学习 + 多人员训练 + 版本回滚 |
| BSR 销量拟合 | 幂律回归 | 锚点标定 + 置信区间估算 |
| 利润 & 指标 | 完整体系 | NP / ROI / ROIC / ITO / 五维度对比 / FBA / VAT |
| 历史追踪 | 每日快照 | 价格 / BSR / 评分趋势 + Excel 导出 |

## 技术栈

- 后端：Python Flask + SQLite
- 插件：Chrome Manifest V3 (Content Script + Popup)
- 算法：NumPy + SciPy (幂律回归)
- 导出：OpenPyXL (Excel with formatting)

## 快速启动

```bash
cd server
pip install flask flask-cors requests lxml openpyxl numpy scipy beautifulsoup4
python app.py
```

服务器启动后访问 `http://127.0.0.1:5000/api/stats` 验证。

## Chrome 插件安装

1. 浏览器打开 `chrome://extensions/`
2. 开启"开发者模式"
3. 点击"加载已解压的扩展程序"
4. 选择 `extension/` 目录

## API 端点

### 采集
- `POST /api/scan_category` — 类目扫描
- `POST /api/scrape_detail` — 单品详情
- `POST /api/spider_fission` — 跟卖裂变搜索

### 评分
- `POST /api/scoring/compute` — 机器评分
- `POST /api/scoring/update_weights` — 权重自学习
- `GET /api/scoring/weights` — 查看权重历史

### 利润
- `POST /api/profit/unit` — 单品利润
- `POST /api/profit/full` — 完整指标（ROI/ROIC/ITO）

### BSR
- `POST /api/bsr/estimate` — 销量估算
- `POST /api/bsr/add_anchor` — 添加锚点

### 导出
- `POST /api/export/products` — 导出 Excel（含评分+利润）

## 项目结构

```
├── server/
│   ├── app.py          # Flask 主入口
│   ├── models.py       # SQLite 模型
│   ├── config.py       # 配置（站点/FBA/佣金/VAT）
│   ├── scraper.py      # 爬虫引擎
│   ├── scoring.py      # 评分算法
│   ├── bsr_model.py    # BSR 销量拟合
│   ├── profit.py       # 利润 & 指标
│   ├── history.py      # 历史追踪
│   └── export.py       # Excel 导出
├── extension/
│   ├── manifest.json   # Chrome 插件 Manifest V3
│   ├── popup.html      # 插件弹窗 UI
│   ├── popup.js        # 插件逻辑
│   ├── content.js      # 页面数据提取
│   └── background.js   # 后台 Service Worker
├── requirements.txt
└── run_server.bat
```
