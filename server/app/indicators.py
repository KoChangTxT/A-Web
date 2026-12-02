"""技术指标与信号计算（纯函数，便于阶段2 复用）。"""

import numpy as np
import pandas as pd


def ma(series: pd.Series, n: int) -> pd.Series:
    return series.rolling(n, min_periods=n).mean()


def ema(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(span=n, adjust=False).mean()


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    """DIF / DEA / MACD 柱（国内习惯：柱 = 2*(DIF-DEA)）。"""
    dif = ema(close, fast) - ema(close, slow)
    dea = ema(dif, signal)
    hist = (dif - dea) * 2
    return dif, dea, hist


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder 平滑 RSI。"""
    diff = close.diff()
    up = diff.clip(lower=0)
    down = (-diff).clip(lower=0)
    ru = up.ewm(alpha=1.0 / n, adjust=False).mean()
    rd = down.ewm(alpha=1.0 / n, adjust=False).mean()
    rs = ru / rd.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def boll(close: pd.Series, n: int = 20, k: float = 2.0):
    mid = ma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return mid + k * sd, mid, mid - k * sd


def limit_pct(code: str, name: str = "") -> float:
    """按板块规则返回涨跌停幅度（%）。

    ST 的 5% 只适用于主板；创业板/科创板即便戴帽仍是 20%，北交所统一 30%。
    """
    nm = (name or "").upper().replace(" ", "")
    if code.startswith(("688", "689", "300", "301")):
        return 20.0
    if code.startswith(("8", "4", "920")):
        return 30.0
    return 5.0 if "ST" in nm else 10.0


def compute(df: pd.DataFrame, code: str, name: str = "") -> dict:
    """输入含 c/h/l/v 的 DataFrame，输出指标序列与事件信号。"""
    close = df["c"].astype(float)
    ind = {
        "ma5": ma(close, 5),
        "ma10": ma(close, 10),
        "ma20": ma(close, 20),
        "ma60": ma(close, 60),
        "bollUp": boll(close)[0],
        "bollMid": boll(close)[1],
        "bollLow": boll(close)[2],
        "rsi14": rsi(close, 14),
    }
    dif, dea, hist = macd(close)
    ind.update({"dif": dif, "dea": dea, "macd": hist})

    pct = close.pct_change() * 100
    vol_ma20 = df["v"].astype(float).rolling(20, min_periods=20).mean()
    lp = limit_pct(code, name)

    signals = []
    for i in range(len(df)):
        d = str(df["d"].iloc[i])
        p = pct.iloc[i]
        v = df["v"].iloc[i]
        vm = vol_ma20.iloc[i]
        if pd.notna(p) and pd.notna(vm) and vm > 0 and v >= 2 * vm and abs(p) >= 3:
            signals.append({
                "i": i, "d": d, "type": "vol_spike",
                "text": f"放量 {v / vm:.1f}×，涨跌 {p:+.1f}%",
            })
        if pd.notna(p):
            if p >= lp - 0.35:
                signals.append({"i": i, "d": d, "type": "limit_up", "text": f"涨停 {p:+.1f}%"})
            elif p <= -(lp - 0.35):
                signals.append({"i": i, "d": d, "type": "limit_down", "text": f"跌停 {p:+.1f}%"})
    return {"ind": ind, "signals": signals, "pct": pct}
