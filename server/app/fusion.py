"""阶段四·场内外融合核心：路径统计、文本特征、融合概率与四象限判定。

口径对齐课程 Step 4 讲义：
  - 场内：由历史收益生成 N 条未来 L 日候选路径，统计 μ_ret / σ_vol / P_up / q05 / q95
          （与 KiT eval/cal_metrics.py 的五个量同口径；本环境无 GPU/无 torch，
           故用历史对数收益 bootstrap 生成路径，而非 283.7M 参数的 KiT 主干）。
  - 场外：每条新闻输出 polarity∈[-1,1]、event、impact∈[0,1]、half_life(交易日)，
          按 exp(-λ·Δt) 衰减聚合为 S_ext / I_ext / D_ext。
  - 融合：Z_in + Z_ext 经 vol_gate 缩放后 sigmoid 得 P_fusion。
"""

import math

import numpy as np
import pandas as pd

EPS = 1e-9


# ---------------- 场内：候选路径与五个统计量 ----------------

def path_model(close, L=20, N=200, lookback=60, seed=20261222, n_show=16):
    """历史对数收益 bootstrap 生成候选路径，返回 KiT 口径的五个统计量。

    与 KiT 的差别只在“路径从哪来”：KiT 用条件扩散/流模型，这里用近 60 日
    对数收益的重采样（保留厚尾与波动聚集），因此下游公式与指标含义一致。
    """
    c = np.asarray(close, dtype=float)
    if len(c) < lookback + 2:
        lookback = max(10, len(c) - 2)
    r = np.diff(np.log(c))[-lookback:]
    mu, sd = float(np.mean(r)), float(np.std(r, ddof=1))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(r), size=(N, L))
    sims = r[idx]                                   # N×L 日对数收益
    log_rets = sims
    total = log_rets.sum(axis=1)
    mu_ret = float(log_rets.sum(axis=1).mean())
    sigma_vol = float(log_rets.std(axis=1, ddof=1).mean())
    p_up = float((total > 0).mean())
    term = np.exp(total) - 1.0                      # 相对锚点收盘的区间收益
    q05, q25, q75, q95 = [float(x) for x in np.quantile(term, [0.05, 0.25, 0.75, 0.95])]
    paths = np.exp(np.cumsum(sims[:n_show], axis=1))  # 归一化路径（起点=1）
    short = r[-20:] if len(r) >= 20 else r
    return {
        "mu_ret": mu_ret, "sigma_vol": sigma_vol, "p_up": p_up,
        "q05": q05, "q25": q25, "q75": q75, "q95": q95,
        "L": int(L), "N": int(N), "lookback": int(lookback),
        "drift_daily": mu, "sd_daily": sd,
        "sd_short": float(np.std(short, ddof=1)),
        "sd_long": sd,
        "sigma_ref": sd * math.sqrt(L),             # 历史常态下的区间波动
        "sample": [[round(float(v), 4) for v in row] for row in paths],
    }


def path_stats_analytic(close, L=20, lookback=60):
    """滚动回测用的解析版（正态近似），避免逐日重采样，口径与 path_model 一致。"""
    c = np.asarray(close, dtype=float)
    if len(c) < lookback + 2:
        lookback = max(10, len(c) - 2)
    r = np.diff(np.log(c))[-lookback:]
    mu, sd = float(np.mean(r)), float(np.std(r, ddof=1))
    horizon_mu, horizon_sd = mu * L, sd * math.sqrt(L)
    p_up = 0.5 * (1.0 + math.erf(horizon_mu / (horizon_sd * math.sqrt(2) + EPS)))
    z05, z95 = -1.6449, 1.6449
    return {
        "mu_ret": horizon_mu, "sigma_vol": sd, "p_up": p_up,
        "q05": math.expm1(horizon_mu + z05 * horizon_sd),
        "q95": math.expm1(horizon_mu + z95 * horizon_sd),
        "sigma_ref": sd * math.sqrt(L),
    }


# ---------------- 场外：三个文本特征 ----------------

def news_features(events, anchor_hours=None):
    """把已打分的新闻聚合为 S_ext / I_ext / D_ext（时间衰减加权）。

    events: [{polc, I, hl, ts(小时, 距锚点)}, ...]；ts 为发布时间到锚点的间隔小时数。
    """
    if not events:
        return {"S_ext": 0.0, "I_ext": 0.0, "D_ext": 0.0, "n": 0, "w_sum": 0.0}
    ws, vals, ints = [], [], []
    for e in events:
        hl_h = max(1.0, float(e.get("hl") or 1) * 24.0)
        lam = math.log(2) / hl_h
        dt = max(0.0, float(e.get("ts") or 0.0))
        w = math.exp(-lam * dt)
        ws.append(w)
        vals.append(float(e.get("polc") or 0.0) * float(e.get("I") or 0.0))
        ints.append(float(e.get("I") or 0.0))
    ws = np.asarray(ws)
    if ws.sum() <= 0:
        return {"S_ext": 0.0, "I_ext": 0.0, "D_ext": 0.0, "n": 0, "w_sum": 0.0}
    s = float(np.sum(ws * np.asarray(vals)) / ws.sum())
    i_ext = float(np.sum(ws * np.asarray(ints)) / ws.sum())
    sign_sum = float(np.sum(ws * np.sign(vals)))
    d_ext = float(1.0 - abs(sign_sum) / ws.sum())    # 0=一致, 1=完全分歧
    return {"S_ext": float(np.clip(s, -1, 1)), "I_ext": float(np.clip(i_ext, 0, 1)),
            "D_ext": float(np.clip(d_ext, 0, 1)), "n": len(events), "w_sum": float(ws.sum())}


# ---------------- 融合 ----------------

def fuse(pm, nf, a1=1.2, a2=1.0, beta=3.0, clip=2.5):
    """PPT 公式：P_fusion = sigmoid[vol_gate × (Z_in + Z_ext)]。

    Z_in  = a1·tanh(t) + a2·(2·P_up − 1)，t 为区间收益的 t 统计量（有界化，防止强趋势把
            sigmoid 顶到 0.9999）；
    Z_ext = β·S_ext·I_ext/(1+D_ext)；
    vol_gate 用“近 20 日波动 / 60 日基准波动”刻画波动放大：过热时压低场外信号权重。
    """
    t_stat = pm["mu_ret"] / (pm["sigma_vol"] + EPS)
    z_in = a1 * math.tanh(t_stat) + a2 * (2.0 * pm["p_up"] - 1.0)
    z_in = float(np.clip(z_in, -clip, clip))
    z_ext = beta * nf["S_ext"] * nf["I_ext"] / (1.0 + nf["D_ext"])
    ratio = pm.get("sd_short", pm["sd_daily"]) / (pm.get("sd_long", pm["sd_daily"]) + EPS)
    vol_gate = 1.0 / (1.0 + 1.5 * max(0.0, ratio - 1.0))
    z = float(np.clip(vol_gate * (z_in + z_ext), -clip, clip))
    p = 1.0 / (1.0 + math.exp(-z))
    s_fusion = 100.0 * (0.6 * nf["S_ext"] + 0.4 * (2.0 * pm["p_up"] - 1.0))
    return {
        "Z_in": round(z_in, 3), "Z_ext": round(z_ext, 3),
        "vol_gate": round(vol_gate, 3), "Z": round(z, 3),
        "t_stat": round(t_stat, 2), "vol_ratio": round(ratio, 3),
        "P_fusion": round(p, 4), "S_fusion": round(s_fusion, 1),
        "quadrant": quadrant(z_in, nf["S_ext"]),
    }


_QUAD = {
    "I": ("盘面与新闻都偏多", "观察 q75–q95 的上涨空间，警惕利好兑现后的回落"),
    "II": ("新闻利好，盘面却走弱", "检查是否跌破 q25 支撑，利好可能已被提前反应"),
    "III": ("盘面企稳，新闻仍偏空", "观察盘面能否继续修复，等待情绪跟随"),
    "IV": ("盘面与新闻都偏空", "用 q05 估计较差情形，关注下行风险"),
}


def quadrant(z_in, s_ext):
    if z_in >= 0 and s_ext >= 0:
        return "I"
    if z_in < 0 and s_ext >= 0:
        return "II"
    if z_in >= 0 and s_ext < 0:
        return "III"
    return "IV"


def quad_text(q):
    name, act = _QUAD[q]
    return f"象限 {q}：{name}；{act}"


# ---------------- 滚动对照实验 ----------------

def _ridge(X, y, lam=1.0):
    n, d = X.shape
    X1 = np.hstack([np.ones((n, 1)), X])
    A = X1.T @ X1 + lam * np.eye(d + 1)
    A[0, 0] -= lam * 0.0
    return np.linalg.solve(A, X1.T @ y)


def _apply(w, x):
    return float(np.dot(np.append(1.0, x), w))


def _auc(y, s):
    y = np.asarray(y)
    s = np.asarray(s)
    n1, n0 = int((y == 1).sum()), int((y == 0).sum())
    if n1 == 0 or n0 == 0:
        return None
    order = np.argsort(s)
    ranks = np.empty(len(s), float)
    ranks[order] = np.arange(1, len(s) + 1)
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))
