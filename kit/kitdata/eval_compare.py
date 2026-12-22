"""KiT (real, open weights) vs the project's bootstrap surrogate, same anchors / same horizon.

Each anchor: 250 daily bars of history -> 20 trading days ahead, K=64 paths.
KiT is run through the official eval/infer_for_pred.py (one subprocess per anchor, so a bad
window is skipped instead of aborting the batch). Bootstrap is the surrogate used by the web
app: resample 60 daily log-returns with replacement, 20-step compounding, K=64 paths.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

VENV_PY = Path(r"E:\2026-2029\多模态机器学习\A股行情Web\kit\venv\Scripts\python.exe")
KIT = Path(r"E:\2026-2029\多模态机器学习\A股行情Web\kit\KiT-main")
DATA = Path(r"E:\2026-2029\多模态机器学习\A股行情Web\kit\kitdata")
CKPT = KIT / "ckpt" / "step_market_284M_train260410" / "step_market_284M_train260410.pt"
OUT = KIT / "results" / "compare_600809"
CODE = "600809.SH"
LC, LH, K = 250, 20, 64

df = pd.read_parquet(DATA / "ashare" / "1d" / f"{CODE}.parquet")
close = df["close"].to_numpy(dtype=np.float64)
n = len(df)
anchors = list(range(LC, n - LH + 1, 20))[-13:]
print(f"bars={n} anchors={len(anchors)}", flush=True)

OUT.mkdir(parents=True, exist_ok=True)
rows = []
for idx in anchors:
    anchor_ts = pd.Timestamp(df["datetime"].iloc[idx])
    tag = f"{CODE}_1d_{anchor_ts.strftime('%Y%m%d')}"
    npz = OUT / f"{tag}.npz"
    if not npz.is_file():
        cmd = [str(VENV_PY), str(KIT / "eval" / "infer_for_pred.py"),
               "--ckpt", str(CKPT), "--data-root", str(DATA),
               "--case", f"{CODE},1d,{anchor_ts.strftime('%Y-%m-%d')}",
               "--paths", str(K), "--steps", "32", "--no-plot",
               "--per-case-seed", "--out", str(OUT)]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            print(f"[skip] {anchor_ts.date()} :: {(p.stderr or p.stdout).strip().splitlines()[-1][:160]}", flush=True)
            continue
        print(f"[kit] {anchor_ts.date()} :: " + [l for l in p.stdout.splitlines() if "terminal return" in l][0].strip()[:120], flush=True)

    z = np.load(npz)
    prev_close = float(z["prev_close"])
    kit_term = np.log(z["pred_close"][:, -1] / prev_close)
    act = np.log(close[idx + LH] / prev_close)

    rets60 = np.diff(np.log(close[idx - 60: idx + 1]))
    rng = np.random.default_rng(20261222)
    draws = rng.choice(rets60, size=(K, LH), replace=True)
    boot_term = draws.sum(1)

    def metrics(term):
        q05, q50, q95 = np.quantile(term, [0.05, 0.5, 0.95])
        return dict(q05=float(q05), q50=float(q50), q95=float(q95),
                    p_up=float((term > 0).mean()),
                    mae=float(abs(q50 - act)),
                    hit=float((np.sign(q50) == np.sign(act))),
                    inside=float(q05 <= act <= q95),
                    pct=float((term <= act).mean() * 100))

    rows.append(dict(date=str(anchor_ts.date()), actual=float(act),
                     **{f"kit_{k}": v for k, v in metrics(kit_term).items()},
                     **{f"boot_{k}": v for k, v in metrics(boot_term).items()}))

res = pd.DataFrame(rows)
res.to_csv(DATA / "kit_vs_bootstrap_600809.csv", index=False)

summary = {}
for m in ("kit", "boot"):
    summary[m] = dict(
        mae=float(res[f"{m}_mae"].mean()),
        hit=float(res[f"{m}_hit"].mean()),
        coverage=float(res[f"{m}_inside"].mean()),
        pct_mean=float(res[f"{m}_pct"].mean()),
        q_width=float((res[f"{m}_q95"] - res[f"{m}_q05"]).mean()),
    )
summary["n"] = len(res)
(DATA / "kit_vs_bootstrap_600809.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(res.to_string(index=False, float_format=lambda x: f"{x:.4f}"))
print(json.dumps(summary, ensure_ascii=False, indent=2))
