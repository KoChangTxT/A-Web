"""数据层：东方财富 + 新浪 双源、指数退避重试、SQLite 缓存。"""

import os
import socket
import sqlite3
import threading
import time

import akshare as ak
import pandas as pd

socket.setdefaulttimeout(12)  # 防上游挂起把接口拖到几十秒

DB_PATH = os.environ.get("ASTOCK_DB", "/opt/astock/data/astock.db")
_lock = threading.RLock()

BAR_COLS = ["d", "o", "h", "l", "c", "v", "a"]


def _conn():
    d = os.path.dirname(DB_PATH)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=20, check_same_thread=False)
    c.execute(
        "CREATE TABLE IF NOT EXISTS bars(code TEXT, period TEXT, adj TEXT, d TEXT,"
        " o REAL, h REAL, l REAL, c REAL, v REAL, a REAL,"
        " PRIMARY KEY(code, period, adj, d))"
    )
    c.execute("CREATE TABLE IF NOT EXISTS names(code TEXT PRIMARY KEY, name TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    return c


def _meta_get(k):
    with _lock:
        c = _conn()
        r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        c.close()
    return r[0] if r else None


def _meta_set(k, v):
    with _lock:
        c = _conn()
        c.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
        c.commit()
        c.close()


def retry(fn, tries=3, base=0.6):
    err = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # 东财常见 RemoteDisconnected
            err = e
            time.sleep(base * (2 ** i))
    raise err


def sina_symbol(code):
    if code.startswith("6"):
        return "sh" + code
    if code.startswith(("0", "3")):
        return "sz" + code
    return "bj" + code


def _ymd(d):
    return str(d).replace("-", "")[:8]


def _upsert(code, period, adj, df):
    rows = [(
        code, period, adj, str(r["d"]),
        _f(r.get("o")), _f(r.get("h")), _f(r.get("l")), _f(r.get("c")),
        _f(r.get("v")), _f(r.get("a")),
    ) for _, r in df.iterrows()]
    with _lock:
        c = _conn()
        c.executemany(
            "INSERT INTO bars(code,period,adj,d,o,h,l,c,v,a) VALUES(?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(code,period,adj,d) DO UPDATE SET o=excluded.o,h=excluded.h,"
            " l=excluded.l,c=excluded.c,v=excluded.v,a=excluded.a",
            rows,
        )
        c.commit()
        c.close()


def _f(x):
    try:
        v = float(x)
        return None if v != v else v
    except Exception:
        return None


def _read_range(code, period, adj, start, end):
    with _lock:
        c = _conn()
        rows = c.execute(
            "SELECT d,o,h,l,c,v,a FROM bars WHERE code=? AND period=? AND adj=? AND d>=? AND d<=? ORDER BY d",
            (code, period, adj, start, end),
        ).fetchall()
        c.close()
    return pd.DataFrame(rows, columns=BAR_COLS)


def _fetch_daily(code, start, end, adj):
    def em():
        df = ak.stock_zh_a_hist(
            symbol=code, period="daily",
            start_date=_ymd(start), end_date=_ymd(end), adjust=adj,
        )
        df = df.rename(columns={
            "日期": "d", "开盘": "o", "收盘": "c", "最高": "h",
            "最低": "l", "成交量": "v", "成交额": "a",
        })
        df = df[[c for c in BAR_COLS if c in df.columns]].copy()
        if "a" not in df.columns:
            df["a"] = 0.0
        df["d"] = df["d"].astype(str).str[:10]
        return df.sort_values("d"), "eastmoney"

    def sina():
        df = ak.stock_zh_a_daily(
            symbol=sina_symbol(code), start_date=start, end_date=end, adjust=adj,
        )
        df = df.rename(columns={
            "date": "d", "open": "o", "close": "c", "high": "h",
            "low": "l", "volume": "v", "amount": "a",
        })
        df = df[[c for c in BAR_COLS if c in df.columns]].copy()
        if "a" not in df.columns:
            df["a"] = 0.0
        df["d"] = df["d"].astype(str).str[:10]
        df["v"] = pd.to_numeric(df["v"], errors="coerce") / 100.0  # 股 -> 手，与东财口径统一
        return df.sort_values("d"), "sina"

    # 实测：阿里云 IP 上东财常被风控，新浪更稳，故新浪优先、东财兜底
    try:
        return retry(sina, 2)
    except Exception:
        return retry(em, 2)


def daily(code, start, end, adj="qfq", ttl=300):
    key = f"daily|{code}|{adj}"
    ts = _meta_get(key)
    fresh = ts is not None and (time.time() - float(ts) < ttl)
    cached = _read_range(code, "daily", adj, start, end)
    covers = False
    if len(cached) > 0:
        try:
            first = pd.to_datetime(str(cached["d"].iloc[0])).date()
            covers = first <= (pd.to_datetime(start).date() + pd.Timedelta(days=7))
        except Exception:
            covers = True
    if fresh and covers:
        return cached, "cache"
    try:
        df, src = _fetch_daily(code, start, end, adj)
        if len(df):
            _upsert(code, "daily", adj, df)
            _meta_set(key, str(time.time()))
    except Exception:
        if len(cached) == 0:
            raise
        return cached, "cache"
    return _read_range(code, "daily", adj, start, end), src


_min_cache = {}


def minute(code, period="1", ttl=30):
    k = (code, period)
    t, df, src = _min_cache.get(k, (0, None, ""))
    if df is not None and time.time() - t < ttl:
        return df, "cache"

    def em():
        d = ak.stock_zh_a_hist_min_em(symbol=code, period=period, adjust="")
        d = d.rename(columns={
            "时间": "d", "开盘": "o", "收盘": "c", "最高": "h",
            "最低": "l", "成交量": "v", "成交额": "a",
        })
        d = d[[c for c in BAR_COLS if c in d.columns]].copy()
        if "a" not in d.columns:
            d["a"] = 0.0
        d["d"] = d["d"].astype(str).str[:16]
        return d.sort_values("d"), "eastmoney"

    def sina():
        # adjust 必须为空串：akshare 的分钟线 qfq 只返回成交量，OHLC 全是 NaN
        d = ak.stock_zh_a_minute(symbol=sina_symbol(code), period=period, adjust="")
        d = d.rename(columns={
            "day": "d", "open": "o", "high": "h", "low": "l",
            "close": "c", "volume": "v", "amount": "a",
        })
        d = d[[c for c in BAR_COLS if c in d.columns]].copy()
        if "a" not in d.columns:
            d["a"] = 0.0
        d["d"] = d["d"].astype(str).str[:16]
        for col in ("o", "h", "l", "c", "a"):
            d[col] = pd.to_numeric(d[col], errors="coerce")
        d["v"] = pd.to_numeric(d["v"], errors="coerce") / 100.0  # 股 -> 手
        return d.sort_values("d"), "sina"

    try:
        df, src = retry(sina, 2)
    except Exception:
        df, src = retry(em, 2)
    _min_cache[k] = (time.time(), df, src)
    return df, src


_idx_cache = {}


def index_daily(symbol="sh000300", days=250, ttl=600):
    t, df = _idx_cache.get(symbol, (0, None))
    if df is not None and time.time() - t < ttl:
        return df.tail(days), "cache"
    d = retry(lambda: ak.stock_zh_index_daily(symbol=symbol), 2)
    d = d.rename(columns={"date": "d", "open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"})
    d["d"] = d["d"].astype(str).str[:10]
    if "a" not in d.columns:
        d["a"] = 0.0
    d = d[[c for c in BAR_COLS if c in d.columns]].sort_values("d")
    _idx_cache[symbol] = (time.time(), d)
    return d.tail(days), "sina"


_spot = {"t": 0, "df": None, "src": ""}


def spot(ttl=60):
    """全市场快照，东财优先、新浪兜底；失败返回 None。"""
    if _spot["df"] is not None and time.time() - _spot["t"] < ttl:
        return _spot["df"], _spot["src"]

    def norm(df, src):
        cols = list(df.columns)
        code_col = next((c for c in ["代码", "code", "symbol"] if c in cols), None)
        name_col = next((c for c in ["名称", "name"] if c in cols), None)
        price_col = next((c for c in ["最新价", "trade", "price"] if c in cols), None)
        pct_col = next((c for c in ["涨跌幅", "changepercent"] if c in cols), None)
        vol_col = next((c for c in ["成交量", "volume"] if c in cols), None)
        amt_col = next((c for c in ["成交额", "amount"] if c in cols), None)
        turn_col = next((c for c in ["换手率", "turnoverratio"] if c in cols), None)
        if not code_col:
            raise ValueError("快照缺少代码列")
        out = pd.DataFrame({
            "code": df[code_col].astype(str).str.extract(r"(\d{6})")[0],
            "name": df[name_col].astype(str) if name_col else "",
            "price": pd.to_numeric(df[price_col], errors="coerce") if price_col else None,
            "pct": pd.to_numeric(df[pct_col], errors="coerce") if pct_col else None,
            "vol": pd.to_numeric(df[vol_col], errors="coerce") if vol_col else None,
            "amt": pd.to_numeric(df[amt_col], errors="coerce") if amt_col else None,
            "turn": pd.to_numeric(df[turn_col], errors="coerce") if turn_col else None,
        }).dropna(subset=["code"])
        return out, src

    try:
        df, src = retry(lambda: ak.stock_zh_a_spot_em(), 2), "eastmoney"
    except Exception:
        df, src = retry(lambda: ak.stock_zh_a_spot(), 2), "sina"
    df, src = norm(df, src)
    _spot.update({"t": time.time(), "df": df, "src": src})
    _store_names(df)
    return df, src


def _store_names(df):
    try:
        rows = [(r.code, str(r.name)) for r in df.itertuples() if r.code]
        with _lock:
            c = _conn()
            c.executemany(
                "INSERT INTO names(code,name) VALUES(?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name",
                rows,
            )
            c.commit()
            c.close()
    except Exception:
        pass


def _needs_fix(nm, code):
    """快照源常带除权前缀或截断（如 XD贵州茅），需要全量简称表兜底。"""
    return (not nm) or nm == code or nm[:2] in ("XD", "XR", "DR") or len(nm) <= 3


def _full_names(ttl=86400):
    """东财/交易所全量简称表，落库并每天刷一次，用于修正前缀与截断。"""
    k = "fullnames_ts"
    ts = _meta_get(k)
    if ts and time.time() - float(ts) < ttl:
        return
    df = retry(lambda: ak.stock_info_a_code_name(), 1)
    rows = [(str(r.code).zfill(6), str(r.name)) for r in df.itertuples()]
    if not rows:
        return
    with _lock:
        c = _conn()
        c.executemany(
            "INSERT INTO names(code,name) VALUES(?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name",
            rows,
        )
        c.commit()
        c.close()
    _meta_set(k, str(time.time()))


def name_of(code):
    with _lock:
        c = _conn()
        r = c.execute("SELECT name FROM names WHERE code=?", (code,)).fetchone()
        c.close()
    nm = r[0] if r else ""
    if _needs_fix(nm, code):
        try:
            _full_names()
        except Exception:
            pass
        with _lock:
            c = _conn()
            r2 = c.execute("SELECT name FROM names WHERE code=?", (code,)).fetchone()
            c.close()
        if r2 and not _needs_fix(r2[0], code):
            return r2[0]
    if nm and not _needs_fix(nm, code):
        return nm
    try:
        df, _ = spot()
        r = df[df["code"] == code]
        if len(r):
            return str(r.iloc[0]["name"])
    except Exception:
        pass
    return code


def _amt_yuan(x):
    """'29.47亿' / '1234万' / '0.5' -> 元（float）；无法解析返回 None。"""
    if x is None:
        return None
    s = str(x).strip().replace(",", "").rstrip("%")
    if not s or s == "-":
        return None
    try:
        if s.endswith("亿"):
            return float(s[:-1]) * 1e8
        if s.endswith("万"):
            return float(s[:-1]) * 1e4
        return float(s)
    except Exception:
        return None


_flow_cache = {}


def moneyflow(code, ttl=300):
    """新浪个股资金流快照（即时）：流入/流出/净额/成交额/换手率。

    接口按全市场分页扫描，结果按代码进内存缓存，TTL 内不再重复抓取。
    """
    now = time.time()
    hit = _flow_cache.get(code)
    if hit and now - hit[0] < ttl:
        return hit[1], "cache"

    df = retry(lambda: ak.stock_fund_flow_individual(symbol="即时"), 2)
    df = df.rename(columns={"股票代码": "code", "股票简称": "name"})
    df["code"] = df["code"].astype(str).str.zfill(6)
    row = df[df["code"] == code]
    if len(row) == 0:
        raise ValueError(f"{code} 不在资金流快照中")
    r = row.iloc[0]
    out = {
        "name": str(r["name"]),
        "price": _f(r.get("最新价")),
        "pct": _amt_yuan(r.get("涨跌幅")),
        "turnover": _amt_yuan(r.get("换手率")),
        "in_amt": _amt_yuan(r.get("流入资金")),
        "out_amt": _amt_yuan(r.get("流出资金")),
        "net": _amt_yuan(r.get("净额")),
        "amount": _amt_yuan(r.get("成交额")),
    }
    _flow_cache[code] = (now, out)
    return out, "sina"


def search(q, limit=20):
    q = (q or "").strip()
    if not q:
        return []
    try:
        spot(ttl=300)
    except Exception:
        pass
    with _lock:
        c = _conn()
        rows = c.execute(
            "SELECT code,name FROM names WHERE code LIKE ? OR name LIKE ? LIMIT ?",
            (f"%{q}%", f"%{q}%", limit),
        ).fetchall()
        c.close()
    return [{"code": r[0], "name": r[1]} for r in rows]
