"""端到端冒烟：多板块代码 × 接口时延（冷/热），输出 JSON 供报告引用。"""
import json
import time
import urllib.request

BASE = "http://127.0.0.1:8000"
CODES = [
    ("600519", "沪主板"),
    ("000001", "深主板"),
    ("300750", "创业板"),
    ("688111", "科创板"),
    (("920023", "北交所")),
    ("600079", "沪主板(ST)"),
]


def get(path):
    t0 = time.perf_counter()
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        body = json.loads(r.read().decode())
        ms = (time.perf_counter() - t0) * 1000
        code = r.status
    return body, ms, code


rows = []
for code, board in CODES:
    try:
        b, cold, _ = get(f"/api/kline?code={code}&days=250")
        b2, warm, _ = get(f"/api/kline?code={code}&days=250")
        m = b["meta"]
        rows.append({
            "code": code, "board": board, "name": m["name"],
            "limit": m["limit_pct"], "n": m["count"],
            "first": m["first"], "last": m["last"],
            "source": m["source"], "cold_ms": round(cold), "warm_ms": round(warm),
        })
    except Exception as e:  # noqa: BLE001
        rows.append({"code": code, "board": board, "error": f"{type(e).__name__}: {e}"})

print(json.dumps(rows, ensure_ascii=False, indent=1))

