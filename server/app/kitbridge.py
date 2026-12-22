"""KiT 真实生成路径的离线缓存桥接。

本机/线上后端所在的机器没有 torch 与 GPU，无法在线跑 284M 的条件扩散主干，因此 KiT 的
推理在「离线 GPU 端」执行（kit/live_kit.py），把与 fusion.path_model 同口径的五个统计量
写成 JSON 缓存，后端按 (股票代码, 锚点日期) 命中即用真值，未命中再回落到 bootstrap 替身。

缓存文件：data/kit_cache/<6位代码>.json
"""
from __future__ import annotations

import json
import os
from pathlib import Path

CACHE_DIR = Path(os.environ.get("ASTOCK_KIT_CACHE",
                                Path(__file__).resolve().parents[1] / "data" / "kit_cache"))

META_KEYS = ("engine", "ckpt", "k_paths", "steps", "solver", "precision",
             "anchor_ts", "created", "device", "prev_close", "future_ts")


def lookup(code: str, anchor_day: str):
    """返回命中锚点日的 KiT 缓存（dict），否则 None。"""
    p = CACHE_DIR / f"{str(code).strip()[-6:]}.json"
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    stats = doc.get("stats")
    if not isinstance(stats, dict) or "q05" not in stats:
        return None
    if str(doc.get("anchor", ""))[:10] != str(anchor_day)[:10]:
        return None
    return doc


def merge(pm: dict, doc: dict) -> dict:
    """把 KiT 真值统计覆盖到 bootstrap 的路径统计上，并保留引擎标记。"""
    st = doc["stats"]
    out = {**pm, **{k: v for k, v in st.items() if k != "sample"}}
    out["sample"] = st.get("sample") or pm.get("sample")
    out["engine"] = "KiT-284M"
    return out


def meta(doc: dict) -> dict:
    return {k: doc.get(k) for k in META_KEYS}
