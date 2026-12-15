# A 股行情可视化系统（课程大作业 · 阶段一 / 二 / 三）

输入股票代码 → 取真实 A 股行情 → 前端渲染 K 线 / 成交量 / 技术指标 / 资金流向；阶段二接入真实场外资讯源，完成清洗、去重与前端展示。前后端分离，公网可访问。

- 代码仓库：<https://github.com/KoChangTxT/A-Web>
- 线上地址：<http://123.56.133.42:8080>
- 深链接：`?code=600519&tab=kline`、`?code=600519&tab=minute`、`?code=600519&tab=compare`、`?code=600519&tab=money`、`?code=600519&tab=news`
- 阶段一报告：[`report/main.pdf`](report/main.pdf)（LaTeX 源码 [`report/main.tex`](report/main.tex)）
- 阶段二报告：[`report2/main.pdf`](report2/main.pdf)（LaTeX 源码 [`report2/main.tex`](report2/main.tex)）
- 阶段三报告：[`report3/main.pdf`](report3/main.pdf)（LaTeX 源码 [`report3/main.tex`](report3/main.tex)）

## 功能

| 模块 | 内容 |
| --- | --- |
| 检索 | 6 位代码直接加载；输入框带 260 ms 防抖的联想下拉 |
| 日 K | K 线 + MA5/10/20/60 + BOLL(20,2)，成交量柱（涨红跌绿）+ 量能 MA5，MACD 柱与 DIF/DEA，RSI14 可选叠加右轴；单实例三 grid 共享 x 轴与十字光标，dataZoom 可缩放 |
| 分时 | 当日 1 分钟价格 + 逐分钟成交量，可选 5/15/30/60 分钟 |
| 大盘对比 | 个股与指数（默认 sh000300）归一化到起点 100 的双线 + 区间收益、相关系数、beta |
| 资金流向 | 新浪当日资金流快照：流入 / 流出 / 净额 / 成交额 / 换手率，前端以流入、流出、净额柱状图呈现，内存缓存 300 s |
| 事件标记 | 窗口内自动标注「放量（≥2×20 日均量）」「涨停」「跌停」，散点 + 底部 chip 列表 |
| 资讯（阶段二） | 三源聚合（东财个股新闻 / 财联社电报 / 东财全球快讯），清洗去 HTML 与噪声、两级去重（归一化哈希 + 二元组 Jaccard≥0.85），按相关性优先、时间倒序展示，附原始条数、两类重复数、去重率与落库统计 |
| 快照卡 | 最新收盘、涨跌幅、成交量/成交额、RSI/MACD/MA20 |

## 架构

```
Browser ──React 18 + Vite + ECharts 5──┐
                                      │ nginx :8080  (/api → 反代, 其余 → /var/www/astock)
                                      ▼
                              FastAPI (uvicorn, 2 workers)
                                      ▼
                        数据层：新浪优先 → 东财兜底
                              + SQLite 缓存 (bars/names/meta)
```

```
server/app/data.py        双源抓取、重试退避、SQLite 缓存、口径归一、资金流快照
server/app/indicators.py  MA / BOLL / RSI / MACD、涨跌停阈值、事件信号
server/app/main.py        FastAPI 端点 + CORS
server/app/news.py        阶段二：资讯三源抓取、清洗、两级去重、相关性排序与落库
server/deploy/            systemd unit、nginx 配置、冒烟脚本
web/src/charts.js         ECharts option 构造器（K线/分时/对比/资金流）
web/src/App.jsx           页面与交互
report/                   一页纸 LaTeX 报告与截图
```

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 服务状态、缓存计数 |
| GET | `/api/search?q=` | 代码/名称联想 |
| GET | `/api/kline?code=&days=&adj=` | 日线 + 全部指标 + 事件信号 |
| GET | `/api/minute?code=&period=` | 当日分时（1/5/15/30/60 分钟） |
| GET | `/api/index?symbol=&days=` | 指数日线 |
| GET | `/api/quote?code=` | 最新快照 |
| GET | `/api/compare?code=&symbol=&days=` | 个股 vs 指数归一化序列与统计 |
| GET | `/api/moneyflow?code=` | 当日资金流快照：流入 / 流出 / 净额 / 成交额 / 换手率 |
| GET | `/api/news?code=&q=&limit=` | 场外资讯：三源聚合、清洗去重后的条目，附 raw/dup_exact/dup_near/kept/rel 统计 |

`/api/kline` 返回：`meta{code,name,period,adjust,source,count,first,last,limit_pct}`、`bars[{d,o,h,l,c,v,a}]`、`ind{ma5…macd}`、`signals[{i,d,type,text}]`。

## 口径（全部在代码里显式声明）

- **复权**：统一 `qfq` 前复权。
- **成交量单位**：手。新浪原始为「股」，除以 100 折算；东财原生为「手」。
- **涨跌停阈值**：主板 ST 5%、主板 10%、创业板/科创板 20%（戴帽仍 20%）、北交所 30%；判定容差 `|pct| >= limit - 0.35`。
- **指标**：MA 为简单均线；MACD(12,26,9)，柱 `= 2×(DIF−DEA)`；RSI14 用 Wilder 平滑（`ewm(alpha=1/14)`）；BOLL(20,2)，标准差 `ddof=0`。
- **缓存**：日线 TTL 300 s，分时 30 s；命中缓存前校验 `min(d_cached) <= d_start + 7 天`，避免短窗口缓存污染长窗口请求。

## 本地开发

```bash
# 后端
cd server
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload                     # http://127.0.0.1:8000

# 前端（另开终端）
cd web
npm install
npm run dev                                       # http://127.0.0.1:5173，/api 已代理到 :8000
```

离线校验（不启浏览器，用 ECharts SSR 渲染三个 option，检查 SVG 是否非空）：

```bash
cd web && node scripts/validate.mjs
```

## 部署（Ubuntu 22.04）

```bash
apt install -y python3-venv python3-dev build-essential nginx
python3 -m venv /opt/astock/venv && /opt/astock/venv/bin/pip install -r requirements.txt
# app 代码放 /opt/astock/app，systemd unit 与 nginx 配置见 server/deploy/
systemctl enable --now astock && systemctl reload nginx
# 前端构建产物放 /var/www/astock
```

## 已知限制

- 北交所 83xxxx / 43xxxx 老代码无可用日线源（新浪、腾讯均不提供，东财对云厂商出口 IP 间歇限流），920xxx 段正常。
- 分时只取最近一个交易日；盘中最后一根 K 线为未完成数据。
- 无实时推送、无回测；免费额度单机，未做压力测试。
- 资讯链路暂无定时抓取调度、无情感极性；近似重复阈值 0.85 偏严，本次快照未触发近似重复。
- 资金流为新浪当日快照，缺少历史序列；东财主力资金流接口在云服务器出口被风控，未能接入。

## 数据来源与声明

新浪财经、东方财富（经 akshare 封装的公开接口）。仅供课程演示，不构成投资建议。
