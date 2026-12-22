"""Live KiT inference at the latest bar, exported as a stats cache the web app can read.

The app runs on a 2-vCPU box without torch, so the GPU inference happens offline here and the
five KiT statistics (same definitions as fusion.path_model) are cached per instrument.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch

KIT = Path(r"E:\2026-2029\多模态机器学习\A股行情Web\kit\KiT-main")
sys.path.insert(0, str(KIT))

from kit_v1.data.calendar import bars_per_day, load_trading_days  # noqa: E402
from kit_v1.data.normalize import load_stats  # noqa: E402
from kit_v1.infer import (denormalize_paths, flow_sample, load_model_and_config,  # noqa: E402
                          paths_to_ohlcv, prepare_inference_window)

MARKET, SCALE, LH = "ashare", "1d", 20


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="600809.SH")
    ap.add_argument("--data-root", type=Path, default=KIT.parent / "kitdata")
    ap.add_argument("--ckpt", type=Path,
                    default=KIT / "ckpt" / "step_market_284M_train260410" / "step_market_284M_train260410.pt")
    ap.add_argument("--paths", type=int, default=128)
    ap.add_argument("--steps", type=int, default=32)
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--out", type=Path,
                    default=Path(r"E:\2026-2029\多模态机器学习\A股行情Web\server\data\kit_cache"))
    args = ap.parse_args()

    data_root = args.data_root
    instruments = json.loads((data_root / "instruments.json").read_text(encoding="utf-8"))
    if args.code not in instruments:
        raise SystemExit(f"{args.code} is not in instruments.json")
    stats = load_stats(data_root / "stats.json")
    tdays = load_trading_days(data_root / "trade_dates.csv")

    df = pd.read_parquet(data_root / MARKET / SCALE / f"{args.code}.parquet")
    model, cfg = load_model_and_config(str(args.ckpt), "tiny", args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device).eval()
    Lc, Lh = cfg.data.window_for(SCALE)
    assert Lh == LH

    inst = instruments[args.code]
    win = prepare_inference_window(
        df, MARKET, SCALE, Lc=Lc, Lh=Lh, stats=stats, soft_clip_c=cfg.data.soft_clip_c,
        half_life_days=cfg.data.vol_ema_half_life_days,
        sector_id=int(inst.get("sector", 0)), inst_id=int(inst.get("vocab_index", 0)),
        trading_days=tdays)
    if win["n_pad"] != 0:
        raise SystemExit("history shorter than the model window")

    paths = flow_sample(model, win["x_ctx"], win["cond"], Lh=Lh, steps=args.steps, solver="euler",
                        n_paths=args.paths, cfg_w=1.0, hist_cfg_w=1.0,
                        generator=torch.Generator().manual_seed(args.seed), device=device,
                        precision="bf16" if device.type == "cuda" else "fp32")
    feats = denormalize_paths(paths, MARKET, SCALE, stats, c=cfg.data.soft_clip_c)[0]
    pred = {k: np.asarray(v, dtype=np.float64) for k, v in paths_to_ohlcv(feats, win["prev_close"], win["prev_ema"], win["half_life_bars"]).items()}

    prev_close = float(win["prev_close"])
    close = pred["close"]                                     # [K, Lh]
    log_path = np.log(close / prev_close)                     # 累计对数收益
    prices = np.concatenate([np.full((close.shape[0], 1), prev_close), close], axis=1)
    daily_log = np.diff(np.log(prices), axis=1)               # [K, Lh] 日对数收益

    term = np.expm1(log_path[:, -1])
    q05, q25, q50, q75, q95 = [float(x) for x in np.quantile(term, [0.05, 0.25, 0.5, 0.75, 0.95])]
    mu_ret = float(log_path[:, -1].mean())
    sigma_vol = float(daily_log.std(axis=1, ddof=1).mean())
    p_up = float((term > 0).mean())

    hist = df["close"].to_numpy(dtype=np.float64)
    r60 = np.diff(np.log(hist))[-60:]
    sd_long = float(np.std(r60, ddof=1))
    sd_short = float(np.std(np.diff(np.log(hist))[-20:], ddof=1))

    anchor = pd.Timestamp(win["ctx_timestamps"][-1])
    sample = np.exp(log_path[:16])                            # 归一化路径（起点=1）
    out = {
        "code": args.code,
        "anchor": anchor.strftime("%Y-%m-%d"),
        "anchor_ts": anchor.strftime("%Y-%m-%d %H:%M"),
        "prev_close": prev_close,
        "engine": "KiT-284M",
        "ckpt": args.ckpt.name,
        "k_paths": args.paths, "steps": args.steps, "solver": "euler", "precision": "bf16",
        "device": torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu",
        "created": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "future_ts": [pd.Timestamp(t).strftime("%Y-%m-%d") for t in win["future_timestamps"]],
        "stats": {
            "mu_ret": mu_ret, "sigma_vol": sigma_vol, "p_up": p_up,
            "q05": q05, "q25": q25, "q75": q75, "q95": q95,
            "L": LH, "N": args.paths, "lookback": 60,
            "drift_daily": mu_ret / LH, "sd_daily": sd_long,
            "sd_short": sd_short, "sd_long": sd_long,
            "sigma_ref": sd_long * math.sqrt(LH),
            "sample": [[round(float(v), 4) for v in row] for row in sample],
        },
    }
    args.out.mkdir(parents=True, exist_ok=True)
    dst = args.out / f"{args.code.split('.')[0]}.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"anchor {out['anchor_ts']} prev_close {prev_close:.2f} -> 20 日 terminal "
          f"q05 {q05:+.2%} q50 {q50:+.2%} q95 {q95:+.2%}  P_up {p_up:.3f}  sigma_vol {sigma_vol:.4f}")
    print(f"written {dst}")


if __name__ == "__main__":
    main()
