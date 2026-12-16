# A股 · 商品期货 本地金融终端

一个本地行情看板：FastAPI 后端 + 浏览器深色终端界面（Bloomberg 风格），盘中约 4 秒刷新，覆盖 A 股与六大期货交易所。所有数据来自公开行情接口，**免费、无需注册 token**，仅供个人研究参考。

## 界面预览

![金融终端界面](src/ScreenShot.png)

## 功能一览

| 模块 | 说明 |
| --- | --- |
| 指数总览 | 上证 / 深成 / 创业板 / 科创50 / 沪深300 / 中证500 / 中证1000，两市成交额、涨跌家数 |
| 板块热力 | 行业 / 概念板块热力图 + 板块列表 |
| 五类榜单 | 涨幅榜 / 跌幅榜 / 成交额榜 / 换手率榜，点击加入自选 |
| 自选行情 | 默认热门名单，可搜索添加（代码或名称）、删除；本地持久化到 `data/watchlist.json` |
| 个股详情 | 分时（价格+均价+昨收基准+分钟量）、日K / 周K / 月K（前复权，MA5/10/20） |
| 期货全景 | 六大交易所主连合约一屏，按交易所分屏；最新、涨跌幅、成交量、持仓、增仓 |
| 期限结构 | 任选品种查看全部月份合约价格曲线 + 持仓分布，主力合约高亮 |
| 期货K线 | 主连日K / 5分钟K线 |
| 多页导航 | 九个页面统一品牌头部与页签导航（当前页高亮 + 实时时钟），公共样式抽离到 `static/common.css` |
| 7×24 资讯 | 财经全球直播快讯 |
| 价格预警 | 自选股 / 期货品种的现价与涨跌幅阈值，触发弹窗 + 提示音，本地持久化到 `data/alerts.json`，触发记录保留最近 100 条 |
| 行业估值页 `/valuation` | 申万一级行业 PE / PE-TTM / PB / 股息率及历史分位，近一月/近一年涨幅，分位配色、任意列排序 |

底部研究页 `/bottom`:股债利差、实际风险溢价 ERP（剥离 CPI）、席勒 CAPE（10 年通胀调整盈利），15 年分位 × PE 分位信号矩阵（区分强/弱信号，识别利率驱动的假信号），五指数可切换
![底部研究页](src/bottom.png)

经济数据页 `/econ`:14 个与股市关联性强的宏观指标：PMI、10Y 国债、USDCNH、金银比、M1-M2 剪刀差、LPR、新增信贷、融资余额（叠加大盘）、PPI/CPI、北向成交额、GDP、工业增加值、社零、存准率
![经济数据页](src/econ.png)

套利策略页 `/arb`:八组产业链价差：热卷-不锈钢、玻璃生产利润、养殖利润、炼焦利润、MTO 利润、铜铝比价、压榨利润、裂解利润（配比参考信易科技策略文章），Z-score(30 日) + 历史分位 + 各腿价格对照
![套利策略页](src/arb.png)

期货专题页 `/futures` :全品种列表→ 快照卡 / 期限结构 / 多周期K线（日K~1分钟）
![期货专题页](src/futures.png)

申万指数页 `/sw`:申万宏源研究五大分类：市场表征(9)/一级行业(31)/风格指数(17)日频表（收盘/涨跌/换手/PE/PB/股息/市值，可排序搜索），大类风格六大板块与金创指数卡片，任选指数近 500 日走势（点位 + 日涨跌柱）
![申万指数页](src/sw.png)

板块行业页 `/sectors`:汇总卡 + 行业热力图（面积=成交额、颜色=涨跌幅）+ 可搜索排序明细表，行业/概念切换
![板块行业页](src/sectors.png)

复盘日报页 `/review`:收盘速览：指数摘要、市场情绪判级、板块三联（领涨/领跌/热门概念）、榜单三联、自选表现、期货异动
![复盘日报页](src/review.png)

## 安装与运行

环境要求：Python 3.9+（推荐 3.10+）

**必须在项目内的虚拟环境 `.venv` 中安装依赖并运行**，避免污染系统 Python。`.venv/` 已在 `.gitignore` 中忽略，不要提交。

macOS / Linux：

```bash
# 1. 进入项目目录
cd fin-terminal

# 2. 创建并激活虚拟环境
python3 -m venv .venv
source .venv/bin/activate

# 3. 安装依赖
python -m pip install -r requirements.txt

# 4. 启动
python run.py
```

Windows（PowerShell）：

```powershell
cd fin-terminal
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run.py
```

启动后会自动打开浏览器：`http://localhost:8000`

不激活虚拟环境时，也可以直接用其中的解释器，效果相同：

```bash
.venv/bin/python -m pip install -r requirements.txt   # 安装
.venv/bin/python run.py                               # 启动（Windows: .venv\Scripts\python.exe run.py）
```

依赖更新后需重新执行 `python -m pip install -r requirements.txt`；删除 `.venv/` 重新创建即可得到干净环境。

自定义端口 / 局域网访问（可选）：

```bash
PORT=8000 HOST=127.0.0.1 python run.py      # 默认
HOST=0.0.0.0 python run.py                  # 同一 WiFi 下的手机也能访问
NO_OPEN=1 python run.py                     # 不自动开浏览器
```

Windows PowerShell 下环境变量需写成 `$env:PORT="8000"; $env:NO_OPEN="1"; python run.py`。

## 数据源自动降级

任何一路失效都会自动切换到下一路，全部失效时进入演示数据模式（界面会标注"演示数据"），保证页面永不空白。底部状态栏实时显示每一路的连通状态（✓/✗）。

几点说明：

- 免费接口均为 Level-1 快照（约 3~5 秒级），不是逐笔 tick；要逐笔行情需要 miniQMT/券商接口或付费数据源。
- 北向资金盘中数据自 2024 年起已停止披露，看板用"涨跌家数 + 两市成交额"替代。
- 盘中（A股 9:30-11:30 / 13:00-15:00，期货含夜盘）4-5 秒刷新；收盘后自动降为分钟级刷新，减少无谓请求。
- 涨跌家数来自东方财富，若东财接口被限流会显示 "—"，属正常降级。

## 目录结构

```
fin-terminal/
├── run.py               # 启动入口
├── requirements.txt     # 依赖：fastapi / uvicorn / requests
├── app/
│   ├── main.py          # FastAPI 路由（行情/榜单/板块/期货/K线/分时/资讯/自选/预警）
│   ├── sources.py       # 多源数据层
│   ├── poller.py        # 后台轮询器（缓存、交易时段感知、预警引擎）
│   ├── store.py         # 自选/预警本地持久化
│   └── static/          # 前端（index.html / terminal.css / app.js / echarts 离线包）
└── data/                # 运行时生成：watchlist.json / alerts.json / triggered.json
```

## 常用自定义

- **改默认自选**：编辑 `app/store.py` 里的 `DEFAULT_WATCHLIST`，或删除`data/watchlist.json` 后重启；界面里也可以直接增删。
- **预警冷却**：同一规则 5 分钟内不重复触发，改 `app/poller.py` 的`_ALERT_COOLDOWN`。
- **刷新频率**：改 `app/poller.py` `_loop` 里的间隔（默认盘中 4-5 秒）。
- **界面配色**：`app/static/terminal.css` 顶部 `:root` 变量（红涨绿跌、金色强调）。

## 免责声明

本工具仅用于个人行情查看与研究，数据来自公开互联网接口，可能存在延迟或差错，不构成任何投资建议。请遵守各数据源的使用条款，勿高频滥用（程序已内置收盘降频）。
