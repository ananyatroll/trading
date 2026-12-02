"""
Backtester — walk the real strategy over a candle CSV, trade it on the
paper broker, and report the numbers that matter.

CSV format: time,open,high,low,close,volume  (one symbol, primary timeframe;
the same series is resampled naively for the confirmation timeframe —
good enough for a sanity check, not a research paper).

Usage:  python backtest.py candles_EURUSD.csv EURUSD
"""
import asyncio
import csv
import sys

from brokers.paper import PaperBroker
from core.strategy import ConfluenceStrategy


def load(path: str) -> list[dict]:
    with open(path) as f:
        return [{"time": int(r["time"]), "open": float(r["open"]), "high": float(r["high"]),
                 "low": float(r["low"]), "close": float(r["close"]),
                 "volume": float(r.get("volume", 0))} for r in csv.DictReader(f)]


async def run(path: str, symbol: str):
    candles = load(path)
    if len(candles) < 500:
        print(f"Need at least 500 candles, got {len(candles)}")
        return
    broker = PaperBroker()
    strat = ConfluenceStrategy()
    window = 260
    equity_curve = []

    for i in range(window, len(candles)):
        hist = candles[: i + 1]
        broker.set_candles(symbol, hist)
        for closed in broker.on_tick(symbol, hist[-1]["close"]):
            pass
        if await broker.get_positions():
            continue
        sig = strat.analyse(symbol, hist[-260:], hist[-260:], hist[-1]["close"])
        if sig:
            from core.risk_manager import RiskManager
            inst = await broker.get_instrument(symbol)
            lots = RiskManager().position_size_lots(broker.balance, sig, inst)
            if lots > 0:
                await broker.open_position(symbol, "buy" if sig.direction == "long" else "sell",
                                           lots, sig.sl, sig.tp)
        acc = await broker.get_account()
        equity_curve.append(acc["equity"])

    trades = broker.closed_trades
    wins = [t for t in trades if t["pnl"] > 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] <= 0))
    peak, max_dd = equity_curve[0] if equity_curve else 0, 0.0
    for e in equity_curve:
        peak = max(peak, e)
        if peak:
            max_dd = max(max_dd, (peak - e) / peak * 100)
    print(f"Symbol: {symbol}  candles: {len(candles)}")
    print(f"Trades: {len(trades)}  Win rate: {len(wins) / len(trades) * 100:.1f}%" if trades else "Trades: 0")
    if trades:
        print(f"Net P/L: {sum(t['pnl'] for t in trades):.2f}  Final balance: {broker.balance:.2f}")
        print(f"Profit factor: {gross_win / gross_loss:.2f}" if gross_loss else "Profit factor: inf")
        print(f"Max drawdown: {max_dd:.2f}%")


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "EURUSD"))
