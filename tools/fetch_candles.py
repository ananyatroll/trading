#!/usr/bin/env python3
"""
Free, no-API-key candle fetcher (Yahoo Finance public chart API).

This is what lets an external AI agent (e.g. Muse via agent_cli.py /
mcp_server.py) be the bot's brain WITHOUT any paid data or LLM keys:
fetch candles -> agent_cli analyse -> the agent reviews and decides ->
agent_cli open (paper by default).

Usage:
    python tools/fetch_candles.py EURUSD 15m data/eurusd_15m.csv
    python tools/fetch_candles.py XAUUSD 1h  data/xauusd_1h.csv

Symbols: EURUSD, GBPUSD, USDJPY, XAUUSD, BTCUSD, ETHUSD
Intervals: 15m (range 5d), 1h (range 1mo), 5m (range 5d), 1d (range 1y)

CAVEAT: XAUUSD is served from COMEX gold futures (GC=F) — prices track
spot gold closely but are NOT identical to Exness XAUUSD quotes. Good
enough for signal generation and paper trading; for live Exness
execution the bot's own broker feed remains the source of truth.
"""
import csv
import json
import sys
import urllib.request
from datetime import datetime, timezone

YAHOO = {
    "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "USDJPY": "USDJPY=X",
    "XAUUSD": "GC=F", "BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD",
}
RANGES = {"5m": "5d", "15m": "5d", "1h": "1mo", "1d": "1y"}


def fetch(symbol: str, interval: str) -> list[dict]:
    ysym = YAHOO[symbol]
    rng = RANGES.get(interval, "5d")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ysym)}"
           f"?interval={interval}&range={rng}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    result = data["chart"]["result"][0]
    ts = result["timestamp"]
    q = result["indicators"]["quote"][0]
    rows = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        rows.append({
            "time": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "open": o, "high": h, "low": l, "close": c,
            "volume": (q.get("volume") or [0] * len(ts))[i] or 0,
        })
    return rows


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        return 1
    symbol, interval, out = sys.argv[1].upper(), sys.argv[2], sys.argv[3]
    rows = fetch(symbol, interval)
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["time", "open", "high", "low", "close", "volume"])
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({"symbol": symbol, "interval": interval, "candles": len(rows),
                      "last_close": rows[-1]["close"] if rows else None, "file": out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
