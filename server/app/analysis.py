"""阶段四：场内外时空对齐与双路径融合（路线 A｜结果级融合）。

链路（对齐课程 Step 4 讲义）：
  1) 资讯按发布时间 ≤ 锚点 T_anchor 硬过滤，并映射到交易日（非交易时段顺延）；
  2) LLM 每条输出 polarity∈[-1,1]、event、impact∈[0,1]、half_life(交易日) 四项；
  3) 时间衰减加权聚合成 S_ext / I_ext / D_ext（窗口特征 u_win）；
  4) 由历史收益 bootstrap 生成候选路径，统计 μ_ret / σ_vol / P_up / q05 / q95；
  5) P_fusion = sigmoid[vol_gate·(Z_in + Z_ext)]，配合四象限一致性判断；
  6) 同一份证据库生成四段研判正文与多空辩论（风控裁判给裁决）。
"""

import json
import math
import os
import re
import time
import urllib.request
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import data as D
from . import fusion as F
from . import indicators as I
from . import kitbridge as KB
from . import news as N

DS_URL = "https://api.deepseek.com/chat/completions"
DS_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
_KEY_FILE = os.environ.get("DEEPSEEK_KEY_FILE", "/opt/astock/.deepseek_key")

# 固定事件词表：既约束 LLM 输出，也让前端图谱节点可枚举
EVENTS = ["业绩增长", "业绩下滑", "业绩预告", "增持回购", "减持", "分红",
          "并购重组", "定增融资", "监管处罚", "诉讼", "高管变动",
          "产品涨价", "订单中标", "产能扩张", "政策利好", "行业景气", "风险提示"]

WIN_DAYS = 5          # u_win 窗口：锚点前 5 个交易日
_llm_stat = {"calls": 0, "errors": []}


def _key():
    k = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if k:
        return k
    try:
        with open(_KEY_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _llm(messages, max_tokens=900, temperature=0.2, json_mode=False):
    """调用 DeepSeek；失败重试一次并抛错，由上层降级。"""
    k = _key()
    if not k:
        raise RuntimeError("未配置 DEEPSEEK_API_KEY")
    body = {"model": DS_MODEL, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    last = None
    for i in range(2):
        try:
            req = urllib.request.Request(
                DS_URL, data=data,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {k}"})
            r = urllib.request.urlopen(req, timeout=90)
            _llm_stat["calls"] += 1
            j = json.loads(r.read())
            return j["choices"][0]["message"]["content"]
        except Exception as e:
            last = e
            time.sleep(1.2 * (i + 1))
    _llm_stat["errors"].append(f"{type(last).__name__}: {last}")
    raise last


def _json_block(text, kind="["):
    """从 LLM 回复里抠出 JSON（容忍 ```json 围栏与前后废话）。"""
    if text is None:
        raise ValueError("空回复")
    s = text.strip()
    s = re.sub(r"^```(?:json)?|```$", "", s, flags=re.M).strip()
    if kind == "[":
        a, b = s.find("["), s.rfind("]")
    else:
        a, b = s.find("{"), s.rfind("{")
        b = s.rfind("}")
    if a < 0 or b <= a:
        raise ValueError(f"无 JSON 片段: {s[:120]}")
    return json.loads(s[a:b + 1])


# ---------------- 情感缓存（四项：极性/事件/强度/半衰期） ----------------

def _sent_table():
    c = D._conn()
    c.execute("CREATE TABLE IF NOT EXISTS sentiment4("
              "key TEXT PRIMARY KEY, polc REAL, ev TEXT, I REAL, hl REAL, ts REAL)")
    c.commit()
    return c


def _sent_load(keys):
    out = {}
    if not keys:
        return out
    with D._lock:
        c = _sent_table()
        q = ",".join("?" * len(keys))
        for k, polc, ev, inten, hl, _ts in c.execute(
                f"SELECT key,polc,ev,I,hl,ts FROM sentiment4 WHERE key IN ({q})", keys):
            out[k] = {"polc": float(polc), "ev": ev or "其他",
                      "I": float(inten), "hl": float(hl)}
        c.close()
    return out


def _sent_store(rows):
    if not rows:
        return
    with D._lock:
        c = _sent_table()
        now = time.time()
        c.executemany(
            "INSERT INTO sentiment4(key,polc,ev,I,hl,ts) VALUES(?,?,?,?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET polc=excluded.polc,ev=excluded.ev,"
            " I=excluded.I,hl=excluded.hl,ts=excluded.ts",
            [(r["key"], float(r["polc"]), r["ev"], float(r["I"]),
              float(r["hl"]), now) for r in rows])
        c.commit()
        c.close()


_SYS = ("你是 A 股卖方研究员。对每条新闻给出四项结构化判断："
        "polarity 为该股受影响的方向与程度（-1 强利空 ~ +1 强利好，可为小数）；"
        f"event 从固定词表取 1 个：{'、'.join(EVENTS)}，无明确事件填「其他」；"
        "impact 为影响强度 0~1（越大越可能改变价格）；"
        "half_life 为该影响衰减到一半所需的交易日数（1~60 的整数，突发利空偏小、"
        "制度与基本面变化偏大）。只输出 JSON，不要解释。")


def _batch_prompt(items, name):
    lines = []
    for i, it in enumerate(items):
        body = (it.get("summary") or "")[:110].replace("\n", " ")
        lines.append(f"{i}. {it['title']}｜{body}")
    user = (f"标的：{name}。下面是 {len(items)} 条新闻。"
            "输出 JSON 对象 {\"r\":[{\"i\":0,\"polarity\":0.84,\"event\":\"订单中标\","
            "\"impact\":0.90,\"half_life\":16}, ...]}，"
            "r 必须与输入条数一一对应，i 用输入序号。\n\n" + "\n".join(lines))
    return [{"role": "system", "content": _SYS},
            {"role": "user", "content": user}]


def score_items(items, name, batch=15, cap=60):
    """批量抽取四项特征；命中缓存的条目不再调用 LLM。"""
    items = items[:cap]
    keys = [it["key"] for it in items]
    cached = _sent_load(keys)
    todo = [it for it in items if it["key"] not in cached]
    fresh = []
    for s in range(0, len(todo), batch):
        chunk = todo[s:s + batch]
        try:
            txt = _llm(_batch_prompt(chunk, name), max_tokens=1200,
                       temperature=0, json_mode=True)
            got = _json_block(txt, "{").get("r", [])
        except Exception:
            continue
        for row in got:
            try:
                i = int(row["i"])
                if not 0 <= i < len(chunk):
                    continue
                ev = str(row.get("event") or "其他").strip()
                if ev not in EVENTS:
                    ev = "其他"
                fresh.append({
                    "key": chunk[i]["key"],
                    "polc": float(np.clip(float(row.get("polarity", 0)), -1, 1)),
                    "ev": ev,
                    "I": float(np.clip(float(row.get("impact", 0)), 0, 1)),
                    "hl": float(np.clip(float(row.get("half_life", 5)), 1, 60)),
                })
            except Exception:
                continue
    _sent_store(fresh)
    merged = dict(cached)
    merged.update({r["key"]: {k: r[k] for k in ("polc", "ev", "I", "hl")} for r in fresh})
    out = []
    for it in items:
        s = merged.get(it["key"])
        if s:
            out.append({**it, **s})
    return out, {"scored": len(out), "cached": len(cached),
                 "llm_cached": len(out) - len(fresh), "fresh": len(fresh)}


# ---------------- 时间对齐 ----------------

def _anchor_ts(day):
    """交易日锚点：当日 15:00（收盘）；预测只能使用此前的信息。"""
    return f"{day} 15:00"


def _align_day(pub, tdays):
    """新闻归属交易日：锚点前算当日，锚点后/非交易日顺延到下一个交易日。"""
    s = str(pub or "").strip()
    if len(s) < 10:
        return None
    d, hm = s[:10], s[11:16]
    for j, t in enumerate(tdays):
        if t >= d:
            if t == d and hm and hm >= "15:00":
                return tdays[j + 1] if j + 1 < len(tdays) else t
            return t
    return None


def _hours_to(pub, anchor):
    try:
        p = datetime.strptime(str(pub)[:16], "%Y-%m-%d %H:%M")
        a = datetime.strptime(anchor, "%Y-%m-%d %H:%M")
        return max(0.0, (a - p).total_seconds() / 3600.0)
    except Exception:
        return 0.0


# ---------------- 主链路 ----------------

def compose(code, days=120, cap=60):
    """一站式：取数 → 对齐 → 量化 → 路径统计 → 融合 → 生成分析。"""
    _llm_stat["calls"] = 0
    _llm_stat["errors"] = []

    name = D.name_of(code)
    end = date.today()
    start = end - timedelta(days=int(days * 1.7) + 40)
    df, src = D.daily(code, start.isoformat(), end.isoformat(), "qfq")
    if df is None or len(df) < 30:
        raise RuntimeError(f"{code} 行情不足，无法研判")
    df = df.tail(days).reset_index(drop=True)
    ind = I.compute(df, code, name)
    tdays = [str(x)[:10] for x in df["d"]]
    anchor_day = tdays[-1]
    anchor = _anchor_ts(anchor_day)

    # 1) 场外文本：只保留发布时间 ≤ 锚点的资讯（时间对齐硬约束）
    news = N.fetch(code=code, limit=180)
    raw_items = [{"key": f"{it['site']}|{it['title']}", "title": it["title"],
                  "summary": it["summary"], "pub": it["pub"], "site": it["site"],
                  "url": it["url"], "rel": it["rel"]} for it in news["items"]]
    before = len(raw_items)
    raw_items = [i for i in raw_items
                 if str(i["pub"])[:16] <= anchor and str(i["pub"])[:10] >= tdays[0]]
    dropped_future = before - len(raw_items)
    raw_items.sort(key=lambda i: -i["rel"])
    scored, sstat = score_items(raw_items, name, cap=cap)

    # 2) 逐条映射到交易日 + 计算到锚点的衰减
    rows = []
    for it in scored:
        d = _align_day(it["pub"], tdays)
        if not d:
            continue
        rows.append({**it, "day": d,
                     "gap_h": _hours_to(it["pub"], _anchor_ts(d)) if d != anchor_day
                     else _hours_to(it["pub"], anchor)})

    # 3) 日频特征（个股相关 1.0、弱相关 0.3）+ 5 日窗口聚合
    day_feat = {}
    for r in rows:
        w = 1.0 if r["rel"] else 0.3
        a = day_feat.setdefault(r["day"], {"n": 0, "s": 0.0, "ws": 0.0, "items": []})
        a["n"] += 1
        a["s"] += r["polc"] * r["I"] * w
        a["ws"] += w
        a["items"].append({**r, "w": w})
    daily = []
    for d in tdays:
        a = day_feat.get(d)
        daily.append({"d": d, "n": a["n"] if a else 0,
                      "pos": sum(1 for x in (a["items"] if a else []) if x["polc"] > 0),
                      "neg": sum(1 for x in (a["items"] if a else []) if x["polc"] < 0),
                      "neu": sum(1 for x in (a["items"] if a else []) if x["polc"] == 0),
                      "score": round(100 * a["s"] / a["ws"], 1) if a and a["ws"] else 0.0})

    # 情绪序列：日频得分做 5 日 EMA（无新闻日沿用前值）
    s_series = pd.Series([x["score"] for x in daily])
    n_series = pd.Series([x["n"] for x in daily])
    ema = s_series.where(n_series > 0).ewm(span=5, adjust=False).mean().ffill().fillna(0)
    sent_index = float(np.clip(ema.iloc[-1], -100, 100))
    n_recent = int(n_series.tail(10).sum())
    pos_r = int(sum(x["pos"] for x in daily[-10:]))
    neg_r = int(sum(x["neg"] for x in daily[-10:]))

    # 4) 窗口特征 u_win = [S_ext, I_ext, D_ext]：锚点前 5 个交易日、按半衰期衰减
    win = set(tdays[-WIN_DAYS:])
    win_items = [{**r, "ts": r["gap_h"]} for r in rows if r["day"] in win and r["rel"]]
    nf = F.news_features(win_items)

    # 5) 场内：候选路径与五个统计量（优先用离线 GPU 跑出的 KiT 真值，未覆盖则 bootstrap 替身）
    close = df["c"].astype(float)
    pm = F.path_model(close.values, L=20, N=200)
    kit_doc = KB.lookup(code, tdays[-1])
    if kit_doc:
        pm = KB.merge(pm, kit_doc)
    else:
        pm["engine"] = "bootstrap"

    # 6) 融合
    fs = F.fuse(pm, nf)
    p_fusion, q = fs["P_fusion"], fs["quadrant"]

    # 盘面辅助特征（仍保留，用于正文与事件表）
    ma20 = float(ind["ind"]["ma20"].iloc[-1]) if pd.notna(ind["ind"]["ma20"].iloc[-1]) else float(close.iloc[-1])
    ma60 = float(ind["ind"]["ma60"].iloc[-1]) if pd.notna(ind["ind"]["ma60"].iloc[-1]) else ma20
    rsi = float(ind["ind"]["rsi14"].iloc[-1]) if pd.notna(ind["ind"]["rsi14"].iloc[-1]) else 50.0
    macd = float(ind["ind"]["macd"].iloc[-1]) if pd.notna(ind["ind"]["macd"].iloc[-1]) else 0.0
    ret5 = float(close.iloc[-1] / close.iloc[-6] - 1) * 100 if len(close) > 6 else 0.0
    ret20 = float(close.iloc[-1] / close.iloc[-21] - 1) * 100 if len(close) > 21 else 0.0
    v = df["v"].astype(float)
    vol_ratio = float(v.iloc[-1] / v.tail(20).mean()) if v.tail(20).mean() > 0 else 1.0

    tech_parts = [
        float(np.clip((rsi - 50) * 2.5, -100, 100)),
        float(np.clip(np.sign(macd) * 40, -100, 100)),
        float(np.clip((10 if close.iloc[-1] > ma20 else -10)
                      + (15 if ma20 > ma60 else -15), -100, 100)),
        float(np.clip(ret5 * 6, -100, 100)),
    ]
    tech_score = float(np.mean(tech_parts))

    flow = {"net": None, "amount": None, "ratio": 0.0, "ok": False}
    try:
        mf, _ = D.moneyflow(code)
        flow.update({"net": mf.get("net"), "amount": mf.get("amount"), "ok": True})
        if mf.get("amount"):
            flow["ratio"] = float(mf["net"] or 0) / float(mf["amount"]) * 100
    except Exception:
        pass
    flow_score = float(np.clip(100.0 * math.tanh(flow["ratio"] / 12.0), -100, 100))

    # 7) 事件 → 盘面异常（σ 口径）与次日反应
    pct = close.pct_change() * 100
    gap = (df["o"].astype(float) / close.shift(1) - 1) * 100
    body = (df["c"].astype(float) - df["o"].astype(float)) / df["o"].astype(float) * 100
    def _z(series, i, win=20):
        seg = series.iloc[max(0, i - win):i]
        if len(seg) < 8 or seg.std(ddof=1) == 0:
            return None
        return float((series.iloc[i] - seg.mean()) / seg.std(ddof=1))
    day_idx = {d: i for i, d in enumerate(tdays)}
    events = []
    for r in rows:
        i = day_idx.get(r["day"])
        if i is None:
            continue
        events.append({
            "d": r["day"], "title": r["title"], "site": r["site"], "url": r["url"],
            "pol": 1 if r["polc"] > 0 else -1 if r["polc"] < 0 else 0,
            "polc": round(r["polc"], 2), "I": round(r["I"], 2), "hl": int(r["hl"]),
            "score": round(r["polc"] * r["I"] * 100, 1),
            "events": [r["ev"]],
            "decay_w": round(math.exp(-math.log(2) / max(1.0, r["hl"] * 24) * r["gap_h"]), 3),
            "pct": round(float(pct.iloc[i]), 2) if pd.notna(pct.iloc[i]) else None,
            "next_pct": round(float(pct.iloc[i + 1]), 2) if i + 1 < len(pct) and pd.notna(pct.iloc[i + 1]) else None,
            "vol_ratio": round(float(v.iloc[i] / v.iloc[max(0, i - 20):i].mean()), 2) if i >= 5 else None,
            "z_gap": None if _z(gap, i) is None else round(_z(gap, i), 2),
            "z_body": None if _z(body, i) is None else round(_z(body, i), 2),
            "z_vol": None if _z(v, i) is None else round(_z(v, i), 2),
        })
    # 同标签事件的次日同向命中率（可检验的经验关系）
    hit = {}
    for tag in {e["events"][0] for e in events}:
        arr = [e for e in events if e["events"][0] == tag and e["next_pct"] is not None]
        if not arr:
            continue
        ok = sum(1 for e in arr if (e["pol"] > 0 and e["next_pct"] > 0)
                 or (e["pol"] < 0 and e["next_pct"] < 0))
        hit[tag] = {"n": len(arr), "hit": round(ok / len(arr), 2)}
    for e in events:
        h = hit.get(e["events"][0])
        e["tag_hit"] = h["hit"] if h else None
        e["tag_n"] = h["n"] if h else None

    strong = [e for e in events if e["events"] != ["其他"]]
    weak = [e for e in events if e["events"] == ["其他"]]

    def _rank(lst):
        return sorted(lst, key=lambda x: (x["d"], abs(x["score"])), reverse=True)

    events = _rank(strong)[:16] + _rank(weak)[:8]
    events.sort(key=lambda x: (x["d"], abs(x["score"])), reverse=True)

    facts = {
        "标的": f"{name}({code})", "锚点": anchor, "最新价": float(close.iloc[-1]),
        "MA20": round(ma20, 2), "MA60": round(ma60, 2), "RSI14": round(rsi, 2),
        "MACD柱": round(macd, 3), "近5日涨跌%": round(ret5, 2), "近20日涨跌%": round(ret20, 2),
        "量比(当日/20日均)": round(vol_ratio, 2),
        "μ_ret(20日)": round(pm["mu_ret"], 4), "σ_vol(日)": round(pm["sigma_vol"], 4),
        "P_up": round(pm["p_up"], 3), "q05": round(pm["q05"], 3), "q25": round(pm["q25"], 3),
        "q75": round(pm["q75"], 3), "q95": round(pm["q95"], 3),
        "S_ext": round(nf["S_ext"], 3), "I_ext": round(nf["I_ext"], 3),
        "D_ext": round(nf["D_ext"], 3), "窗口新闻数": nf["n"],
        "P_fusion": p_fusion, "融合分数": fs["S_fusion"], "t统计量": fs["t_stat"],
        "Z_in": fs["Z_in"], "Z_ext": fs["Z_ext"], "vol_gate": fs["vol_gate"], "波动比": fs["vol_ratio"],
        "象限": q, "象限解读": F.quad_text(q),
        "近10日新闻数": n_recent, "近10日利好": pos_r, "近10日利空": neg_r,
        "技术分": round(tech_score, 1), "资金分": round(flow_score, 1),
        "当日主动净买额(亿)": round(flow["net"] / 1e8, 2) if flow["net"] else None,
        "主动净买占比%": round(flow["ratio"], 2),
        "资金分口径": "盘口主动买盘净额/成交额(内外盘)，非主力大单口径",
    }
    top_events = [f"{e['d']} {e['title'][:30]}[{e['events'][0]}]"
                  f"(极性{e['polc']},强度{e['I']},半衰期{e['hl']}日,当日{e['pct']}%,"
                  f"次日{e['next_pct']}%)" for e in (strong[:8] or events[:8])]

    report = _gen_report(facts, top_events, name, events[:4])
    debate = _gen_debate(facts, top_events, name)

    cser = close.tolist()
    series = [{"d": daily[i]["d"], "c": round(float(cser[i]), 2), "sent": daily[i]["score"],
               "n": daily[i]["n"]} for i in range(max(0, len(daily) - 60), len(daily))]

    return {
        "meta": {"code": code, "name": name, "days": int(len(df)),
                 "source": src, "llm_model": DS_MODEL, "anchor": anchor,
                 "llm_calls": _llm_stat["calls"], "llm_errors": _llm_stat["errors"][:2],
                 "scored": sstat["scored"], "llm_cached": sstat["llm_cached"],
                 "fresh": sstat["fresh"], "news_raw": news["meta"]["raw"],
                 "news_kept": news["meta"]["kept"], "dropped_future": dropped_future,
                 "as_of": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")},
        "sentiment": {"index": round(sent_index, 1), "pos": pos_r, "neg": neg_r,
                      "n": n_recent, "daily": daily[-60:]},
        "news_feat": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in nf.items()},
        "paths": {k: (round(v, 4) if isinstance(v, float) else v)
                  for k, v in pm.items() if k != "sample"} | {"sample": pm["sample"]},
        "fusion": fs,
        "path_engine": pm.get("engine", "bootstrap"),
        "kit": KB.meta(kit_doc) if kit_doc else None,
        "quad_text": F.quad_text(q),
        "technical": {"close": float(close.iloc[-1]), "ma20": round(ma20, 2),
                      "ma60": round(ma60, 2), "rsi": round(rsi, 2), "macd": round(macd, 3),
                      "ret5": round(ret5, 2), "ret20": round(ret20, 2),
                      "vol_ratio": round(vol_ratio, 2)},
        "flow": {"net": flow["net"], "amount": flow["amount"],
                 "ratio": round(flow["ratio"], 2), "ok": flow["ok"]},
        "fuse": {"text": round(nf["S_ext"] * 100, 1), "tech": round(tech_score, 1),
                 "flow": round(flow_score, 1), "total": round(fs["S_fusion"], 1),
                 "tilt": "偏多" if p_fusion >= 0.55 else "偏空" if p_fusion <= 0.45 else "中性"},
        "events": events,
        "series": series,
        "debate": debate,
        "report": report,
        "facts": facts,
    }


def _gen_report(facts, top_events, name, head_events):
    user = ("依据下列结构化事实，写一份面向投研读者的场内外融合研判。要求："
            "1) 4 段，依次为「盘面路径」「舆情与事件」「融合与一致性」「综合判断」；"
            "2) 每段 2~3 句，必须引用具体数字，不得编造事实中没有的数据；"
            "3) 第二段须点明事件的极性、强度、半衰期与盘面异常（跳空/实体/量能 σ 倍数）；"
            "4) 第三段须说明 P_fusion 的构成（Z_in、Z_ext、vol_gate）与四象限结论，"
            "并解释场内外一致或分歧的原因；"
            "5) 结尾一句话给出条件化判断（在什么条件下可能怎样），不得写「必涨」；"
            "6) 引述资金面时说明口径（盘口主动净买额，非主力大单净流入）；纯文本，无 markdown。\n\n"
            f"事实：{json.dumps(facts, ensure_ascii=False)}\n"
            f"近期事件：{json.dumps(top_events, ensure_ascii=False)}\n"
            f"事件明细：{json.dumps(head_events, ensure_ascii=False)[:1500]}")
    try:
        txt = _llm([{"role": "system", "content":
                     "你是严谨的 A 股研究员，只依据给定事实写作，不预测确定价格。"},
                    {"role": "user", "content": user}], max_tokens=1000, temperature=0.3)
        paras = [p.strip() for p in re.split(r"\n{1,}", txt) if p.strip()]
        return {"ok": True, "text": txt.strip(), "paragraphs": paras}
    except Exception as e:
        return {"ok": False, "text": "", "paragraphs": [],
                "error": f"{type(e).__name__}: {e}"}


def _gen_debate(facts, top_events, name):
    user = ("就同一批事实，模拟一场有裁判的多空辩论。输出 JSON："
            "{\"bull\":[\"…\",\"…\",\"…\"],\"bear\":[…],\"referee\":\"裁判给出多空权重与观察条件，"
            "一句话\",\"verdict\":\"一句话结论\"}。"
            "bull 只能用 q75/q95、μ_ret、利好事件；bear 只能用 q05、σ_vol、利空事件；"
            "各 3 条、每条 25 字以内、必须锚定事实里的数字；不得编造未给出的数据。\n\n"
            f"事实：{json.dumps(facts, ensure_ascii=False)}\n"
            f"近期事件：{json.dumps(top_events, ensure_ascii=False)}")
    try:
        txt = _llm([{"role": "system", "content":
                     "你是辩论主持，只允许双方引用给定证据。"},
                    {"role": "user", "content": user}],
                   max_tokens=700, temperature=0.4, json_mode=True)
        j = _json_block(txt, "{")
        return {"ok": True, "bull": j.get("bull", [])[:3], "bear": j.get("bear", [])[:3],
                "referee": j.get("referee") or j.get("verdict", ""),
                "verdict": j.get("verdict", "")}
    except Exception as e:
        return {"ok": False, "bull": [], "bear": [], "referee": "",
                "verdict": "", "error": f"{type(e).__name__}: {e}"}

# ---------------- 滚动对照实验：只用新闻 / 只用盘面 / 两者都用 ----------------

def backtest(code, days=320, L=20, warm=60, min_train=60, horizons=(1, 5, 10)):
    """按时间滚动（不打乱顺序）比较三种特征集的 AUC，并披露新闻覆盖率。

    特征：盘面 = 五个路径统计量 + 5/20 日动量 + 量比；
          场外 = 当日 S_ext / I_ext / D_ext + 是否有新闻。
    模型：逐日重训 Ridge（λ=1），特征用训练段均值方差标准化，避免量纲失衡。
    """
    end = date.today()
    start = end - timedelta(days=int(days * 1.6) + 60)
    df, _src = D.daily(code, start.isoformat(), end.isoformat(), "qfq")
    if df is None or len(df) < warm + min_train + 15:
        raise RuntimeError(f"{code} 历史不足，无法做滚动对照实验")
    df = df.reset_index(drop=True)
    c = df["c"].astype(float).values
    v = df["v"].astype(float).values
    sent = _sent_cache_map(code)

    X_in, X_ext, pct, daystr = [], [], [], []
    for t in range(0, len(c)):
        if t < warm:
            continue
        sub = c[:t + 1]
        ps = F.path_stats_analytic(sub, L=L)
        ret5 = sub[-1] / sub[-6] - 1 if len(sub) > 6 else 0.0
        ret20 = sub[-1] / sub[-21] - 1 if len(sub) > 21 else 0.0
        vr = v[t] / np.mean(v[max(0, t - 19):t + 1]) if t >= 5 else 1.0
        X_in.append([ps["mu_ret"], ps["sigma_vol"], ps["p_up"], ps["q05"], ps["q95"],
                     ret5, ret20, vr])
        d = str(df["d"].iloc[t])[:10]
        day = sent.get(d, {"S": 0.0, "I": 0.0, "D": 0.0, "n": 0})
        X_ext.append([day["S"], day["I"], day["D"], 1.0 if day["n"] else 0.0])
        pct.append(float(c[t + 1] / c[t] - 1) if t + 1 < len(c) else None)
        daystr.append(d)
    X_in, X_ext, daystr = np.asarray(X_in), np.asarray(X_ext), np.asarray(daystr)

    def _fit_eval(X, y, start_i):
        preds, trues = [], []
        for t in range(start_i, len(y)):
            mu, sd = X[:t].mean(0), X[:t].std(0) + 1e-9
            w = F._ridge((X[:t] - mu) / sd, y[:t].astype(float), lam=1.0)
            preds.append(F._apply(w, (X[t] - mu) / sd))
            trues.append(int(y[t]))
        if not preds:
            return None, 0, 0.0
        auc = F._auc(np.asarray(trues), np.asarray(preds))
        acc = float(np.mean([(p > 0.5) == bool(t) for p, t in zip(preds, trues)]))
        return auc, len(trues), acc

    out = {}
    for H in horizons:
        ys = []

        for i in range(len(X_in)):
            t = warm + i
            j = t + H
            ys.append(1 if j < len(c) and c[j] > c[t] else 0)
        y = np.asarray(ys)
        n_lab = len(y)
        res = {}
        for tag, X in (("news_only", X_ext), ("panel_only", X_in),
                       ("fusion", np.hstack([X_in, X_ext]))):
            auc, n, acc = _fit_eval(X, y, min_train)
            res[tag] = {"auc": None if auc is None else round(auc, 3),
                        "n": n, "acc": round(acc, 3)}
        out[f"H{H}"] = res

    have_news = [i for i, r in enumerate(X_ext) if r[3] > 0]
    ev = {"days": len(have_news), "ratio": round(len(have_news) / max(1, len(X_ext)), 3)}
    if have_news:
        hits, mags = [], []
        for i in have_news:
            t = warm + i
            if t + 1 >= len(c):
                continue
            r1 = c[t + 1] / c[t] - 1
            mags.append(abs(r1))
            s = X_ext[i][0]
            if s != 0:
                hits.append(1 if (s > 0) == (r1 > 0) else 0)
        ev["hit_1d"] = round(float(np.mean(hits)), 3) if hits else None
        ev["n_hit"] = len(hits)
        ev["mean_abs_ret_1d"] = round(float(np.mean(mags)) * 100, 2) if mags else None
    return {"code": code, "name": D.name_of(code), "samples": int(len(X_in)),
            "start": daystr[0] if len(daystr) else None,
            "end": daystr[-1] if len(daystr) else None,
            "result": out, "news_coverage": ev,
            "note": "按时间滚动逐日重训 Ridge(λ=1)+标准化；单票日频，样本有限，结论仅作链路验证"}

def _sent_cache_map(code):
    """把缓存里已打分的新闻映射到自然日，得到每日 S_ext / I_ext / D_ext（供回测复用）。"""
    try:
        rows = N.fetch(code=code, limit=180)
    except Exception:
        return {}
    items = [{"key": f"{it['site']}|{it['title']}"} for it in rows.get("items", [])]
    got = _sent_load([i["key"] for i in items])
    if not got:
        return {}
    by = {}
    for it in rows["items"]:
        s = got.get(f"{it['site']}|{it['title']}")
        if not s:
            continue
        d = str(it["pub"])[:10]
        a = by.setdefault(d, {"sp": 0.0, "I": 0.0, "n": 0, "sgn": 0.0})
        a["sp"] += s["polc"] * s["I"]
        a["I"] += s["I"]
        a["sgn"] += 1 if s["polc"] > 0 else -1 if s["polc"] < 0 else 0
        a["n"] += 1
    return {d: {"S": float(np.clip(a["sp"] / max(1, a["n"]), -1, 1)),
                "I": float(np.clip(a["I"] / max(1, a["n"]), 0, 1)),
                "D": float(np.clip(1 - abs(a["sgn"]) / max(1, a["n"]), 0, 1)),
                "n": a["n"]} for d, a in by.items()}