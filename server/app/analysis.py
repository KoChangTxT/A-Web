"""阶段四：场外文本量化 + 场内盘面融合研判。

链路：多源资讯 → 时间对齐到交易日 → LLM 批量情感/事件抽取（带 SQLite 缓存）
      → 日频文本特征 ↔ 同日盘面指标 join → 情绪指数 / 多空合成分 → 可读综合分析。
"""

import json
import os
import re
import time
import urllib.request
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import data as D
from . import indicators as I
from . import news as N

DS_URL = "https://api.deepseek.com/chat/completions"
DS_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
_KEY_FILE = os.environ.get("DEEPSEEK_KEY_FILE", "/opt/astock/.deepseek_key")

# 固定事件词表：既约束 LLM 输出，也让前端图谱节点可枚举
EVENTS = ["业绩增长", "业绩下滑", "业绩预告", "增持回购", "减持", "分红",
          "并购重组", "定增融资", "监管处罚", "诉讼", "高管变动",
          "产品涨价", "订单中标", "产能扩张", "政策利好", "行业景气", "风险提示"]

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
        a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        raise ValueError(f"无 JSON 片段: {s[:120]}")
    return json.loads(s[a:b + 1])


# ---------------- 情感缓存 ----------------

def _sent_table():
    c = D._conn()
    c.execute("CREATE TABLE IF NOT EXISTS sentiment("
              "key TEXT PRIMARY KEY, pol INTEGER, score REAL,"
              " events TEXT, ts REAL)")
    c.commit()
    return c


def _sent_load(keys):
    out = {}
    if not keys:
        return out
    with D._lock:
        c = _sent_table()
        q = ",".join("?" * len(keys))
        for k, pol, score, ev, _ts in c.execute(
                f"SELECT key,pol,score,events,ts FROM sentiment WHERE key IN ({q})", keys):
            out[k] = {"pol": pol, "score": score,
                      "events": [e for e in (ev or "").split("|") if e]}
        c.close()
    return out


def _sent_store(rows):
    if not rows:
        return
    with D._lock:
        c = _sent_table()
        now = time.time()
        c.executemany(
            "INSERT INTO sentiment(key,pol,score,events,ts) VALUES(?,?,?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET pol=excluded.pol,score=excluded.score,"
            " events=excluded.events,ts=excluded.ts",
            [(r["key"], int(r["pol"]), float(r["score"]),
              "|".join(r["events"]), now) for r in rows])
        c.commit()
        c.close()


_SYS = ("你是 A 股卖方研究员。判断每条新闻对该股票的影响："
        "pol=1 偏利好、0 中性、-1 偏利空；score 为影响强度 -100~100；"
        f"events 只能从这些词里选 0~2 个：{'、'.join(EVENTS)}。"
        "只输出 JSON，不要解释。")


def _batch_prompt(items, name):
    lines = []
    for i, it in enumerate(items):
        body = (it.get("summary") or "")[:110].replace("\n", " ")
        lines.append(f"{i}. {it['title']}｜{body}")
    user = (f"标的：{name}。下面是 {len(items)} 条新闻。"
            "输出 JSON 对象 {\"r\":[{\"i\":0,\"pol\":1,\"score\":42,\"events\":[\"业绩增长\"]}, ...]}，"
            "r 必须与输入条数一一对应，i 用输入序号。\n\n" + "\n".join(lines))
    return [{"role": "system", "content": _SYS},
            {"role": "user", "content": user}]


def score_items(items, name, batch=15, cap=60):
    """批量情感/事件抽取；命中缓存的条目不再调用 LLM。"""
    items = items[:cap]
    keys = [it["key"] for it in items]
    cached = _sent_load(keys)
    todo = [it for it in items if it["key"] not in cached]
    fresh = []
    for s in range(0, len(todo), batch):
        chunk = todo[s:s + batch]
        try:
            txt = _llm(_batch_prompt(chunk, name), max_tokens=1100,
                       temperature=0, json_mode=True)
            got = _json_block(txt, "{").get("r", [])
        except Exception:
            continue
        for row in got:
            try:
                i = int(row["i"])
                if not 0 <= i < len(chunk):
                    continue
                evs = [e for e in (row.get("events") or []) if e in EVENTS]
                fresh.append({
                    "key": chunk[i]["key"],
                    "pol": int(np.sign(float(row.get("pol", 0)))),
                    "score": float(np.clip(float(row.get("score", 0)), -100, 100)),
                    "events": evs[:2],
                })
            except Exception:
                continue
    _sent_store(fresh)
    merged = dict(cached)
    merged.update({r["key"]: {"pol": r["pol"], "score": r["score"],
                              "events": r["events"]} for r in fresh})
    out = []
    for it in items:
        s = merged.get(it["key"])
        if not s:
            continue
        out.append({**it, **s})
    return out, {"scored": len(out), "cached": len(cached),
                 "llm_cached": len(out) - len(fresh), "fresh": len(fresh)}


# ---------------- 时间对齐 ----------------

def _trade_days(bars):
    return [str(x) for x in bars["d"]]


def _align_day(pub, tdays):
    """新闻时间 → 归属交易日：收盘前算当日，收盘后/非交易日顺延到下一交易日。

    若顺延后已超出可用行情范围（例如当日收盘后的最新资讯），归入最近一个交易日，
    并在事件的 next_pct 上留空——避免这部分资讯被整批丢弃。
    """
    s = str(pub or "").strip()
    if len(s) < 10:
        return None
    date, hm = s[:10], s[11:16]
    idx = None
    for j, d in enumerate(tdays):
        if d >= date:
            idx = j
            break
    if idx is None:
        return None
    if tdays[idx] == date and hm and hm >= "15:00":
        idx += 1
    if idx >= len(tdays):
        return tdays[-1] if date >= tdays[-1] else None
    return tdays[idx]


# ---------------- 融合 ----------------

def _clip100(x):
    return float(np.clip(x, -100, 100))


def compose(code, days=120, cap=60):
    """一站式：取数 → 对齐 → 量化 → 融合 → 生成分析。"""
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
    tdays = _trade_days(df)

    # 1) 场外文本
    news = N.fetch(code=code, limit=100)
    raw_items = [{"key": f"{it['site']}|{it['title']}", "title": it["title"],
                  "summary": it["summary"], "pub": it["pub"], "site": it["site"],
                  "url": it["url"], "rel": it["rel"]} for it in news["items"]]
    first_day = tdays[0]
    raw_items = [i for i in raw_items if str(i["pub"])[:10] >= first_day]
    # 相关条目排前：个股相关权重 1.0，大盘/行业弱相关条目权重 0.3（只作情绪背景，不进事件图谱）
    raw_items.sort(key=lambda i: -i["rel"])
    scored, sstat = score_items(raw_items, name, cap=cap)

    # 2) 日频文本特征（相关条目权重 1.0，弱相关背景资讯 0.3）
    day_agg = {d: {"n": 0, "pos": 0, "neg": 0, "neu": 0, "s": 0.0, "w": 0.0} for d in tdays}
    for it in scored:
        d = _align_day(it["pub"], tdays)
        if not d:
            continue
        a = day_agg[d]
        w = 1.0 if it["rel"] else 0.3
        a["n"] += 1
        a["w"] += w
        a["s"] += it["score"] * w
        if it["rel"]:
            a["pos" if it["pol"] > 0 else "neg" if it["pol"] < 0 else "neu"] += 1

    daily = []
    for d in tdays:
        a = day_agg[d]
        daily.append({"d": d, "n": a["n"], "pos": a["pos"], "neg": a["neg"],
                      "neu": a["neu"],
                      "score": round(a["s"] / a["w"], 1) if a["w"] else 0.0})
    s_series = pd.Series([x["score"] for x in daily])
    n_series = pd.Series([x["n"] for x in daily])
    # 情绪指数：有新闻日的打分做 5 日指数加权，无新闻日沿用前值（信息衰减）
    ema = s_series.where(n_series > 0).ewm(span=5, adjust=False).mean().ffill().fillna(0)

    n_recent = int(n_series.tail(10).sum())
    pos_r = int(sum(x["pos"] for x in daily[-10:]))
    neg_r = int(sum(x["neg"] for x in daily[-10:]))
    sent_index = _clip100(float(ema.iloc[-1]) + 8.0 * np.sign(pos_r - neg_r) * min(1, abs(pos_r - neg_r) / 5))

    # 3) 盘面特征
    close = float(df["c"].iloc[-1])
    ma20 = float(ind["ind"]["ma20"].iloc[-1]) if pd.notna(ind["ind"]["ma20"].iloc[-1]) else close
    ma60 = float(ind["ind"]["ma60"].iloc[-1]) if pd.notna(ind["ind"]["ma60"].iloc[-1]) else close
    rsi = float(ind["ind"]["rsi14"].iloc[-1]) if pd.notna(ind["ind"]["rsi14"].iloc[-1]) else 50.0
    macd = float(ind["ind"]["macd"].iloc[-1]) if pd.notna(ind["ind"]["macd"].iloc[-1]) else 0.0
    ret5 = float(close / df["c"].iloc[-6] - 1) * 100 if len(df) > 6 else 0.0
    ret20 = float(close / df["c"].iloc[-21] - 1) * 100 if len(df) > 21 else 0.0
    v = df["v"].astype(float)
    vol_ratio = float(v.iloc[-1] / v.tail(20).mean()) if v.tail(20).mean() > 0 else 1.0

    tech_parts = [
        _clip100((rsi - 50) * 2.5),
        _clip100(np.sign(macd) * 40),
        _clip100((10 if close > ma20 else -10) + (15 if ma20 > ma60 else -15)),
        _clip100(ret5 * 6),
    ]
    tech_score = float(np.mean(tech_parts))

    # 4) 资金流（当日快照，失败则置 0 并在 meta 说明）
    flow = {"net": None, "amount": None, "ratio": 0.0, "ok": False}
    try:
        mf, _ = D.moneyflow(code)
        flow.update({"net": mf.get("net"), "amount": mf.get("amount"), "ok": True})
        if mf.get("amount"):
            flow["ratio"] = float(mf["net"] or 0) / float(mf["amount"]) * 100
    except Exception:
        pass
    flow_score = _clip100(100.0 * np.tanh(flow["ratio"] / 12.0))

    text_score = _clip100(sent_index)
    total = 0.45 * text_score + 0.35 * tech_score + 0.20 * flow_score
    tilt = "偏多" if total > 20 else "偏空" if total < -20 else "中性"

    # 5) 事件 → 当日/次日涨跌（供因果图谱）
    pct = (df["c"].astype(float).pct_change() * 100)
    day_idx = {d: i for i, d in enumerate(tdays)}
    events = []
    for it in scored:
        if not it["rel"]:  # 事件图谱只用个股相关资讯，避免大盘噪音
            continue
        d = _align_day(it["pub"], tdays)
        if not d or d not in day_idx:
            continue
        i = day_idx[d]
        events.append({
            "d": d, "title": it["title"], "site": it["site"], "url": it["url"],
            "pol": it["pol"], "score": round(it["score"], 1),
            "events": it["events"] or ["其他"],
            "pct": round(float(pct.iloc[i]), 2) if pd.notna(pct.iloc[i]) else None,
            "next_pct": round(float(pct.iloc[i + 1]), 2) if i + 1 < len(pct) and pd.notna(pct.iloc[i + 1]) else None,
            "vol_ratio": round(float(v.iloc[i] / v.iloc[max(0, i - 20):i].mean()), 2) if i >= 5 else None,
        })
    # 事件排序：先取真正抽到事件的强信号条目，再用中性条目补足图表密度
    strong = [e for e in events if e["events"] and e["events"] != ["其他"]]
    weak = [e for e in events if not (e["events"] and e["events"] != ["其他"])]

    def _rank(lst):
        return sorted(lst, key=lambda x: (x["d"], abs(x["score"])), reverse=True)

    events = _rank(strong)[:16] + _rank(weak)[:8]
    events.sort(key=lambda x: (x["d"], abs(x["score"])), reverse=True)

    facts = {
        "标的": f"{name}({code})", "最新价": close,
        "MA20": round(ma20, 2), "MA60": round(ma60, 2), "RSI14": round(rsi, 2),
        "MACD柱": round(macd, 3), "近5日涨跌%": round(ret5, 2), "近20日涨跌%": round(ret20, 2),
        "量比(当日/20日均)": round(vol_ratio, 2),
        "近10日新闻数": n_recent, "近10日利好": pos_r, "近10日利空": neg_r,
        "情绪指数": round(sent_index, 1), "技术分": round(tech_score, 1),
        "资金分": round(flow_score, 1), "合成分": round(total, 1), "倾向": tilt,
        "当日主动净买额(亿)": round(flow["net"] / 1e8, 2) if flow["net"] else None,
        "主动净买占比%": round(flow["ratio"], 2),
        "资金分口径": "盘口主动买盘净额/成交额(内外盘)，非主力大单口径",
    }
    top_events = [f"{e['d']} {e['title'][:30]}[{'/'.join(e['events'])}]"
                  f"({'利好' if e['pol'] > 0 else '利空' if e['pol'] < 0 else '中性'},{e['score']},当日{e['pct']}%)"
                  for e in (strong[:8] or events[:8])]

    report = _gen_report(facts, top_events, name)
    debate = _gen_debate(facts, top_events, name)

    cser = df["c"].astype(float).tolist()
    series = [{"d": daily[i]["d"], "c": round(cser[i], 2), "sent": daily[i]["score"],
               "n": daily[i]["n"]} for i in range(max(0, len(daily) - 60), len(daily))]

    return {
        "meta": {"code": code, "name": name, "days": int(len(df)),
                 "source": src, "llm_model": DS_MODEL,
                 "llm_calls": _llm_stat["calls"], "llm_errors": _llm_stat["errors"][:2],
                 "scored": sstat["scored"], "llm_cached": sstat["llm_cached"],
                 "fresh": sstat["fresh"], "news_raw": news["meta"]["raw"],
                 "news_kept": news["meta"]["kept"],
                 "as_of": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")},
        "sentiment": {"index": round(sent_index, 1), "pos": pos_r, "neg": neg_r,
                      "n": n_recent, "daily": daily[-60:]},
        "technical": {"close": close, "ma20": round(ma20, 2), "ma60": round(ma60, 2),
                      "rsi": round(rsi, 2), "macd": round(macd, 3),
                      "ret5": round(ret5, 2), "ret20": round(ret20, 2),
                      "vol_ratio": round(vol_ratio, 2)},
        "flow": {"net": flow["net"], "amount": flow["amount"],
                 "ratio": round(flow["ratio"], 2), "ok": flow["ok"]},
        "fuse": {"text": round(text_score, 1), "tech": round(tech_score, 1),
                 "flow": round(flow_score, 1), "total": round(total, 1), "tilt": tilt},
        "events": events,
        "series": series,
        "debate": debate,
        "report": report,
        "facts": facts,
    }


def _gen_report(facts, top_events, name):
    user = ("依据下列结构化事实，写一份面向投研读者的场内外综合分析。要求："
            "1) 4 段，依次为「盘面与量能」「舆情与事件」「资金与情绪」「综合判断」，"
            "2) 每段 2~3 句，必须引用具体数字，不得编造事实中没有的数据，"
            "引述资金面时须说明其口径（盘口主动净买额，非主力大单净流入），避免与资讯中的“主力净流出”混为一谈；"
            "3) 结尾一句话给出倾向与关注点，4) 纯文本，不要 markdown 标题符号。\n\n"
            f"事实：{json.dumps(facts, ensure_ascii=False)}\n"
            f"近期事件：{json.dumps(top_events, ensure_ascii=False)}")
    try:
        txt = _llm([{"role": "system", "content": "你是严谨的 A 股研究员，只依据给定事实写作，不预测股价。"},
                    {"role": "user", "content": user}], max_tokens=900, temperature=0.3)
        paras = [p.strip() for p in re.split(r"\n{1,}", txt) if p.strip()]
        return {"ok": True, "text": txt.strip(), "paragraphs": paras}
    except Exception as e:
        return {"ok": False, "text": "", "paragraphs": [],
                "error": f"{type(e).__name__}: {e}"}


def _gen_debate(facts, top_events, name):
    user = ("就同一批事实，模拟两位分析师辩论。输出 JSON 对象："
            "{\"bull\":[\"观点1\",\"观点2\",\"观点3\"],\"bear\":[...],\"verdict\":\"一句话裁决\"}。"
            "bull 为多头论据、bear 为空头论据，各 3 条，每条 25 字以内，必须锚定事实中的数字。\n\n"
            f"事实：{json.dumps(facts, ensure_ascii=False)}\n"
            f"近期事件：{json.dumps(top_events, ensure_ascii=False)}")
    try:
        txt = _llm([{"role": "system", "content": "你是 A 股首席分析师，正反两面都要讲证据。"},
                    {"role": "user", "content": user}],
                   max_tokens=700, temperature=0.4, json_mode=True)
        j = _json_block(txt, "{")
        return {"ok": True,
                "bull": [str(x)[:60] for x in (j.get("bull") or [])][:3],
                "bear": [str(x)[:60] for x in (j.get("bear") or [])][:3],
                "verdict": str(j.get("verdict") or "")[:120]}
    except Exception as e:
        return {"ok": False, "bull": [], "bear": [], "verdict": "",
                "error": f"{type(e).__name__}: {e}"}
