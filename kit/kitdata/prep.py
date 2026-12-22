"""Build a single-instrument KiT data root from the project's own kline snapshot."""
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
RAW = HERE / "600809_kline.json"
CODE = "600809.SH"

raw = json.loads(RAW.read_text(encoding="utf-8"))
bars = raw["bars"] if isinstance(raw, dict) else raw
df = pd.DataFrame(bars)
df = df.rename(columns={"d": "date", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
df["datetime"] = pd.to_datetime(df["date"]) + pd.Timedelta(hours=15)
df = df[["datetime", "open", "high", "low", "close", "volume"]].sort_values("datetime").reset_index(drop=True)
df["volume"] = df["volume"].astype("float64")
for c in ("open", "high", "low", "close"):
    df[c] = df[c].astype("float64")

out_dir = HERE / "ashare" / "1d"
out_dir.mkdir(parents=True, exist_ok=True)
df.to_parquet(out_dir / f"{CODE}.parquet", index=False)

cal = pd.DataFrame({"date": pd.to_datetime(df["datetime"]).dt.strftime("%Y%m%d")})
cal.to_csv(HERE / "trade_dates.csv", index=False)

print(f"parquet rows={len(df)} range={df.datetime.iloc[0]} .. {df.datetime.iloc[-1]}")
print(df.head(2).to_string())
print(df.tail(2).to_string())
print("volume mean=%.0f  close last=%.2f" % (df.volume.mean(), df.close.iloc[-1]))
