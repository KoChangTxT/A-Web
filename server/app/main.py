"""FastAPI 入口：行情、指标、对比、快照。"""

import os
from datetime import date, timedelta

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from . import data as D
from . import indicators as I
from . import news as N
from . import analysis as A

app = FastAPI(title="A股行情分析 API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _r(x, n=2):
    try:
        v = float(x)
        if np.isnan(v) or np.isinf(v):
            return None
        return round(v, n)
    except Exception:
        return None


def _arr(series, n=2):
    return [_r(v, n) for v in series]


def _bars(df):
    return [
        {"d": str(r.d), "o": _r(r.o), "h": _r(r.h), "l": _r(r.l),
         "c": _r(r.c), "v": _r(r.v, 0), "a": _r(r.a, 0)}
        for r in df.itertuples()
    ]


@app.get("/api/health")
def health():
    try:
        c = D._conn()
        n = c.execute("SELECT COUNT(*) FROM bars").fetchone()[0]
        codes = c.execute("SELECT COUNT(DISTINCT code) FROM bars").fetchone()[0]
        c.close()
    except Exception as e:
        raise HTTPException(500, f"db error: {e}")
    return {"status": "ok", "bars": n, "codes": codes, "db": D.DB_PATH,
            "server_time": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")}


@app.get("/api/search")
def search(q: str = Query("", max_length=40)):
    return {"items": D.search(q)}


@app.get("/api/kline")
def kline(code: str, days: int = Query(250, ge=30, le=1200), adj: str = "qfq"):
    code = code.strip()
    if not code.isdigit() or len(code) != 6:
        raise HTTPException(400, "code 必须是 6 位数字，如 600519")
    end = date.today()
    start = end - timedelta(days=int(days * 1.7) + 30)
    try:
        df, src = D.daily(code, start.isoformat(), end.isoformat(), adj)
    except Exception as e:
        raise HTTPException(503, f"行情源不可用: {type(e).__name__}: {e}")
    if df is None or len(df) < 5:
        raise HTTPException(404, f"{code} 无足够行情数据")

    name = D.name_of(code)
    ind = I.compute(df, code, name)
    offset = max(0, len(df) - days)
    window = df.iloc[offset:]

    arr = {k: _arr(v.iloc[offset:], 3) for k, v in ind["ind"].items()}
    sig = []
    for s in ind["signals"]:
        if s["i"] >= offset:
            sig.append({**s, "i": s["i"] - offset})

    return {
        "meta": {
            "code": code, "name": name, "period": "daily", "adjust": adj,
            "source": src, "count": int(len(window)),
            "first": str(window["d"].iloc[0]), "last": str(window["d"].iloc[-1]),
            "limit_pct": I.limit_pct(code, name),
        },
        "bars": _bars(window),
        "ind": arr,
        "signals": sig[-40:],
    }


@app.get("/api/minute")
def minute(code: str, period: str = Query("1", pattern="^(1|5|15|30|60)$")):
    code = code.strip()
    if not code.isdigit() or len(code) != 6:
        raise HTTPException(400, "code 必须是 6 位数字")
    try:
        df, src = D.minute(code, period)
    except Exception as e:
        raise HTTPException(503, f"分时源不可用: {type(e).__name__}: {e}")
    if df is None or len(df) == 0:
        raise HTTPException(404, "无分时数据")
    # 只返回最近一个交易日的完整会话
    last_day = str(df["d"].iloc[-1])[:10]
    today_rows = df[df["d"].astype(str).str[:10] == last_day]
    return {
        "meta": {"code": code, "name": D.name_of(code), "period": period,
                 "source": src, "trading_day": last_day, "count": int(len(today_rows))},
        "bars": _bars(today_rows),
    }


@app.get("/api/index")
def index(symbol: str = "sh000300", days: int = Query(250, ge=30, le=1200)):
    try:
        df, src = D.index_daily(symbol, days)
    except Exception as e:
        raise HTTPException(503, f"指数源不可用: {type(e).__name__}: {e}")
    return {"meta": {"symbol": symbol, "source": src, "count": int(len(df)),
                     "last": str(df["d"].iloc[-1])},
            "bars": _bars(df)}


@app.get("/api/compare")
def compare(code: str, symbol: str = "sh000300", days: int = Query(120, ge=30, le=600)):
    """个股与指数归一化对比（起点=100），附日收益相关性 beta。"""
    code = code.strip()
    end = date.today()
    start = end - timedelta(days=int(days * 1.7) + 30)
    try:
        sdf, src1 = D.daily(code, start.isoformat(), end.isoformat(), "qfq")
        idf, src2 = D.index_daily(symbol, days + 60)
    except Exception as e:
        raise HTTPException(503, f"数据源不可用: {type(e).__name__}: {e}")

    s = sdf[["d", "c"]].rename(columns={"c": "s"})
    i = idf[["d", "c"]].rename(columns={"c": "i"})
    m = pd.merge(s, i, on="d", how="inner").dropna().tail(days)
    if len(m) < 20:
        raise HTTPException(404, "重叠交易日不足，无法对比")

    sn = (m["s"] / m["s"].iloc[0] * 100).round(2)
    inn = (m["i"] / m["i"].iloc[0] * 100).round(2)
    rs = m["s"].pct_change().dropna()
    ri = m["i"].pct_change().dropna()
    corr = float(rs.corr(ri))
    beta = float(np.cov(rs, ri)[0, 1] / np.var(ri, ddof=1))

    return {
        "meta": {"code": code, "name": D.name_of(code), "symbol": symbol,
                 "source": f"{src1}/{src2}", "count": int(len(m)),
                 "corr": round(corr, 4), "beta": round(beta, 3),
                 "stock_ret": round(float(m["s"].iloc[-1] / m["s"].iloc[0] - 1) * 100, 2),
                 "index_ret": round(float(m["i"].iloc[-1] / m["i"].iloc[0] - 1) * 100, 2)},
        "dates": [str(x) for x in m["d"]],
        "stock": [float(x) for x in sn],
        "index": [float(x) for x in inn],
    }


@app.get("/api/quote")
def quote(code: str):
    code = code.strip()
    try:
        df, src = D.spot()
    except Exception as e:
        raise HTTPException(503, f"快照源不可用: {type(e).__name__}: {e}")
    row = df[df["code"] == code]
    if len(row) == 0:
        raise HTTPException(404, f"{code} 不在快照中")
    r = row.iloc[0]
    return {"code": code, "name": str(r["name"]), "price": _r(r["price"]),
            "pct": _r(r["pct"]), "volume": _r(r["vol"], 0), "amount": _r(r["amt"], 0),
            "turnover": _r(r["turn"], 2), "source": src,
            "as_of": pd.Timestamp.now().strftime("%H:%M:%S")}


@app.get("/api/moneyflow")
def moneyflow(code: str):
    code = code.strip()
    if not code.isdigit() or len(code) != 6:
        raise HTTPException(400, "code 必须是 6 位数字，如 600519")
    try:
        mf, src = D.moneyflow(code)
    except Exception as e:
        raise HTTPException(503, f"资金流源不可用: {type(e).__name__}: {e}")
    return {
        "meta": {"code": code, "name": mf["name"], "source": src,
                 "as_of": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")},
        "price": mf["price"], "pct": mf["pct"], "turnover": mf["turnover"],
        "in_amt": mf["in_amt"], "out_amt": mf["out_amt"],
        "net": mf["net"], "amount": mf["amount"],
    }


@app.get("/api/analysis")
def analysis(code: str = "600519", days: int = Query(120, ge=30, le=250)):
    """阶段四：场外文本量化 × 场内盘面 的时间对齐融合研判。"""
    code = code.strip()
    if not code.isdigit() or len(code) != 6:
        raise HTTPException(400, "code 必须是 6 位数字，如 600519")
    try:
        return A.compose(code, days=days)
    except Exception as e:
        raise HTTPException(503, f"研判链路不可用: {type(e).__name__}: {e}")


@app.get("/api/backtest")
def backtest(code: str = "600519", days: int = Query(250, ge=120, le=500)):
    """阶段四拓展：滚动时间切分对照实验（只用新闻 / 只用盘面 / 两者都用）。"""
    code = code.strip()
    if not code.isdigit() or len(code) != 6:
        raise HTTPException(400, "code 必须是 6 位数字，如 600519")
    try:
        return A.backtest(code, days=days)
    except Exception as e:
        raise HTTPException(503, f"对照实验不可用: {type(e).__name__}: {e}")


@app.get("/api/news")
def api_news(code: str = "", q: str = "", limit: int = Query(30, ge=5, le=100)):
    """场外文本源：清洗 + 去重后的资讯列表，附「原始 N → 去重后 M」统计。"""
    code = code.strip()
    if code and (not code.isdigit() or len(code) != 6):
        raise HTTPException(400, "code 必须是 6 位数字，如 600519")
    try:
        return N.fetch(code=code, q=q.strip(), limit=limit)
    except Exception as e:
        raise HTTPException(503, f"文本源不可用: {type(e).__name__}: {e}")


# 静态前端（可选）：设置 ASTOCK_WEB 指向 dist 目录时，同一端口即可访问页面
_web = os.environ.get("ASTOCK_WEB", "")
if _web and os.path.isdir(_web):
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=_web, html=True), name="web")
