"""场外文本源：个股新闻 / 市场快讯的抓取、清洗、去重与落库。

三类源按可达性依次尝试（东财对云厂商出口 IP 间歇限流，故多源兜底）：
1. eastmoney-news   东方财富 个股新闻      ak.stock_news_em(symbol=code)
2. cls-telegraph    财联社 电报快讯        ak.stock_info_global_cls()
3. eastmoney-global 东方财富 全球快讯      ak.stock_info_global_em()

清洗 = 去 HTML 标签 + 反转义实体 + 压缩空白（含全角空格/零宽字符）
去重 = 标题归一化（去标点、转小写）后取 MD5 做主键去重
       + 标题字符二元组 Jaccard >= 0.85 判为近似重复
"""

import hashlib
import html
import re
import threading
import time

import akshare as ak
import pandas as pd

from . import data as D

_CACHE = {}
_LOCK = threading.RLock()

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[\s\u3000\u200b\ufeff]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_NUMRUN = re.compile(r"(?:\s*[-+]?\d+(?:\.\d+)?\s*){4,}")
_PUNCT = re.compile(
    r"[\s，。、；：？！“”‘’（）《》【】—…·,.!?;:\"'()\[\]{}<>/\\|*#@$%^&+=~`_\-]+"
)

# 各源列名不一致，按别名匹配（先精确、再子串）
_COLS = {
    "title": ("新闻标题", "标题", "title"),
    "content": ("新闻内容", "内容", "摘要", "content", "summary"),
    "site": ("文章来源", "来源", "site", "source"),
    "pub": ("发布时间", "发布日期", "日期", "时间", "pub", "date"),
    "url": ("新闻链接", "链接", "网址", "url"),
}


def _text(x):
    """去标签、反转义、压缩空白。"""
    s = "" if x is None else str(x)
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    return _WS.sub(" ", s).strip()


def _when(x):
    """时间归一为 YYYY-MM-DD HH:MM，解析不了就保留原文。"""
    s = _text(x)
    if not s:
        return ""
    ts = pd.to_datetime(s, errors="coerce")
    return s if pd.isna(ts) else ts.strftime("%Y-%m-%d %H:%M")


def _body(x):
    """正文清洗：东财个别条目正文是网页数字表格残留，中文占比过低即判为噪声丢弃。"""
    t = _text(x)
    if not t:
        return ""
    cjk = len(_CJK.findall(t))
    if cjk < 12 or cjk / max(len(t), 1) < 0.25:
        return ""
    return _WS.sub(" ", _NUMRUN.sub(" ", t)).strip()


def _norm(s):
    return _PUNCT.sub("", _text(s)).lower()


def _key(title, content):
    base = _norm(title) or _norm(content)[:80]
    return hashlib.md5(base.encode("utf-8")).hexdigest()[:16]


def _bigram(s):
    t = _norm(s)
    return {t[i:i + 2] for i in range(len(t) - 1)} or ({t} if t else set())


def _near(a, b, thr=0.85):
    A, B = _bigram(a), _bigram(b)
    return bool(A and B) and len(A & B) / len(A | B) >= thr


def _pick(cols, names):
    for n in names:
        if n in cols:
            return n
    for n in names:
        for c in cols:
            if n in c:
                return c
    return None


def _to_items(df, site):
    """把原始 DataFrame 映射成统一的 dict 列表。"""
    df = df.copy()
    df.columns = [str(c) for c in df.columns]
    cols = list(df.columns)
    m = {k: _pick(cols, v) for k, v in _COLS.items()}
    if not m["title"]:
        raise ValueError(f"{site} 缺少标题列：{cols}")

    items = []
    for rec in df.head(200).to_dict("records"):
        title = _text(rec.get(m["title"]))
        content = _body(rec.get(m["content"])) if m["content"] else ""
        if len(title) < 6 and len(content) < 20:
            continue
        items.append({
            "title": title or content[:60],
            "content": content,
            "src": site,
            "site": _text(rec.get(m["site"])) if m["site"] else site,
            "pub": _when(rec.get(m["pub"])) if m["pub"] else "",
            "url": _text(rec.get(m["url"])) if m["url"] else "",
        })
    return items


def dedup(items):
    """清洗后的去重：完全重复（归一化哈希）+ 近似重复（标题二元组 Jaccard）。"""
    kept, titles, seen = [], [], set()
    stats = {"input": len(items), "dup_exact": 0, "dup_near": 0}
    for it in items:
        k = _key(it["title"], it["content"])
        if k in seen:
            stats["dup_exact"] += 1
            continue
        if any(_near(it["title"], t) for t in titles):
            stats["dup_near"] += 1
            continue
        seen.add(k)
        titles.append(it["title"])
        body = it["content"]
        kept.append(dict(
            it, key=k, n_chars=len(body),
            summary=(body[:120] + "…") if len(body) > 120 else body,
        ))
    stats["kept"] = len(kept)
    return kept, stats


def _store(code, items):
    """落库（同 code + key 覆盖更新），供后续阶段复用。"""
    if not code or not items:
        return
    with D._lock:
        c = D._conn()
        c.execute(
            "CREATE TABLE IF NOT EXISTS news(code TEXT, key TEXT, site TEXT, title TEXT,"
            " pub TEXT, url TEXT, summary TEXT, n_chars INTEGER, fetched REAL,"
            " PRIMARY KEY(code, key))"
        )
        now = time.time()
        c.executemany(
            "INSERT INTO news(code,key,site,title,pub,url,summary,n_chars,fetched)"
            " VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(code,key) DO UPDATE SET"
            " site=excluded.site,pub=excluded.pub,url=excluded.url,"
            " summary=excluded.summary,n_chars=excluded.n_chars,fetched=excluded.fetched",
            [(code, i["key"], i["site"], i["title"], i["pub"], i["url"],
              i["summary"], i["n_chars"], now) for i in items],
        )
        c.commit()
        c.close()


def _sources(code):
    if code:
        yield "eastmoney-news", lambda: ak.stock_news_em(symbol=code)
    yield "cls-telegraph", lambda: ak.stock_info_global_cls(symbol="全部")
    yield "eastmoney-global", lambda: ak.stock_info_global_em()


def fetch(code="", q="", limit=30, ttl=600):
    """多源抓取 → 合并 → 清洗 → 去重 → 相关性排序 → 落库 → 返回前端。

    多源合并的好处：同一条新闻常同时出现在东财和财联社，跨源重复正是
    去重环节能真正吃掉的部分。
    """
    ck = (code, q.lower(), limit)
    hit = _CACHE.get(ck)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]

    items, used, errs, by_src = [], [], [], {}
    for name, fn in _sources(code):
        try:
            got = _to_items(fn(), name)
            if not got:
                raise ValueError("返回 0 条")
            by_src[name] = len(got)
            items.extend(got)
            used.append(name)
        except Exception as e:  # 单源失败不影响整体
            errs.append(f"{name}: {type(e).__name__}: {e}")

    if not items:
        raise RuntimeError("；".join(errs) or "无可用文本源")

    kept, stats = dedup(items)
    if q:
        ql = q.lower()
        kept = [i for i in kept if ql in (i["title"] + i["content"]).lower()]

    # 相关性：个股源命中，或正文出现股票名称/简称（去地域前缀，如"贵州茅台"→"茅台"）→ rel=1
    kw = ""
    alias = ""
    if code:
        try:
            nm = D.name_of(code)
            kw = "" if nm == code else nm
            alias = kw[2:] if len(kw) >= 4 else ""
        except Exception:
            kw = ""
    for i in kept:
        txt = i["title"] + i["content"]
        hit = (kw and kw in txt) or (alias and alias in txt)
        i["rel"] = 1 if (i["src"] == "eastmoney-news" or hit) else 0

    kept.sort(key=lambda i: i["pub"], reverse=True)  # 先按时间倒序
    kept.sort(key=lambda i: -i["rel"])               # 再稳定排序：相关优先

    shown = kept[:limit]
    _store(code, shown)
    out = {
        "meta": {
            "code": code, "query": q, "keyword": kw,
            "source": "+".join(used), "sources": by_src, "errors": errs,
            "raw": stats["input"], "dup_exact": stats["dup_exact"],
            "dup_near": stats["dup_near"], "kept": len(kept),
            "shown": len(shown), "rel": sum(i["rel"] for i in shown),
            "fetched_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "items": [{
            "title": i["title"], "pub": i["pub"], "site": i["site"],
            "url": i["url"], "summary": i["summary"], "n_chars": i["n_chars"],
            "rel": i["rel"], "src": i["src"],
        } for i in shown],
    }
    _CACHE[ck] = (time.time(), out)
    return out
