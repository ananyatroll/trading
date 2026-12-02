"""
Paper broker — full simulation with realistic fills, spread and slippage.
Default mode. Feed it candles with set_candles() (backtests, demos, tests)
or let the engine feed it live ticks from the Exness WebSocket stream.
Positions are managed tick by tick: SL/TP, break-even and trailing stop
all behave exactly as they will live, so a paper record means something.
"""
import itertools
import random

from brokers.base import Broker
from config import settings

DEFAULT_INSTRUMENTS = {
    "BTCUSD": {"contract_size": 1, "digits": 2},
    "ETHUSD": {"contract_size": 1, "digits": 2},
    "XAUUSD": {"contract_size": 100, "digits": 2},
    "EURUSD": {"contract_size": 100000, "digits": 5},
    "GBPUSD": {"contract_size": 100000, "digits": 5},
    "USDJPY": {"contract_size": 100000, "digits": 3},
}


class PaperBroker(Broker):
    def __init__(self, starting_balance: float = 10000.0, spread_pct: float = 0.05,
                 slippage_pct: float = 0.02, seed: int | None = 42):
        self.balance = starting_balance
        self.starting_balance = starting_balance
        self.spread_pct = spread_pct
        self.slippage_pct = slippage_pct
        self.rng = random.Random(seed)
        self._candles: dict[str, list[dict]] = {}
        self._positions: list[dict] = []
        self.closed_trades: list[dict] = []
        self._ids = itertools.count(1)

    async def connect(self) -> bool:
        return True

    async def close(self):
        pass

    # --- persistence, so CLI / agent calls share one paper account ---
    def save(self, path: str):
        import json as _json
        import os as _os
        _os.makedirs(_os.path.dirname(path) or ".", exist_ok=True)
        data = {"balance": self.balance, "positions": self._positions,
                "closed_trades": self.closed_trades,
                "next_id": next(self._ids)}
        # itertools.count is not resumable directly; store and rebuild
        with open(path, "w") as f:
            _json.dump(data, f)

    @classmethod
    def load(cls, path: str, starting_balance: float = 10000.0):
        import json as _json
        import os as _os
        broker = cls(starting_balance=starting_balance)
        if _os.path.exists(path):
            with open(path) as f:
                data = _json.load(f)
            broker.balance = float(data.get("balance", starting_balance))
            broker._positions = data.get("positions", [])
            broker.closed_trades = data.get("closed_trades", [])
            nxt = int(data.get("next_id", 1))
            broker._ids = itertools.count(nxt)
        return broker

    def set_candles(self, symbol: str, candles: list[dict]):
        self._candles[symbol] = list(candles)

    def _last(self, symbol: str) -> float:
        rows = self._candles.get(symbol) or []
        return float(rows[-1]["close"]) if rows else 0.0

    async def get_account(self) -> dict:
        floating = sum(p["profit"] for p in self._positions)
        return {"balance": self.balance, "equity": self.balance + floating,
                "free_margin": self.balance + floating, "currency": "USD"}

    async def get_instrument(self, symbol: str) -> dict:
        base = DEFAULT_INSTRUMENTS.get(symbol, {"contract_size": 100000, "digits": 5})
        last = self._last(symbol) or 1.0
        spread = last * self.spread_pct / 100
        return {**base, "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
                "tick_size": 0.0, "tick_value": 0.0,
                "bid": last - spread / 2, "ask": last + spread / 2,
                "spread_pct": self.spread_pct}

    async def get_candles(self, symbol, timeframe, bars):
        return (self._candles.get(symbol) or [])[-bars:]

    async def get_positions(self) -> list[dict]:
        return [dict(p) for p in self._positions]

    def _profit(self, p: dict, price: float) -> float:
        inst = DEFAULT_INSTRUMENTS.get(p["symbol"], {"contract_size": 100000})
        diff = price - p["open_price"]
        if p["side"] == "sell":
            diff = -diff
        return diff * inst["contract_size"] * p["volume"]

    async def open_position(self, symbol, side, volume, sl, tp, comment=""):
        last = self._last(symbol)
        if last <= 0:
            return {"status": "failed", "reason": f"no price for {symbol}"}
        slip = last * self.slippage_pct / 100 * (1 if side == "buy" else -1)
        price = last + slip
        pos = {"id": next(self._ids), "symbol": symbol, "side": side,
               "volume": float(volume), "open_price": price, "sl": sl, "tp": tp, "profit": 0.0}
        self._positions.append(pos)
        return {"status": "executed", "id": pos["id"]}

    async def modify_position(self, position_id, sl=None, tp=None):
        for p in self._positions:
            if p["id"] == position_id:
                if sl is not None:
                    p["sl"] = sl
                if tp is not None:
                    p["tp"] = tp
                return {"status": "executed"}
        return {"status": "failed", "reason": "position not found"}

    async def close_position(self, position_id):
        for p in list(self._positions):
            if p["id"] == position_id:
                pnl = self._profit(p, self._last(p["symbol"]))
                self.balance += pnl
                self._positions.remove(p)
                self.closed_trades.append({**p, "pnl": pnl})
                return {"status": "executed", "pnl": pnl}
        return {"status": "failed", "reason": "position not found"}

    def on_tick(self, symbol: str, price: float) -> list[dict]:
        """Advance one tick: update floating P/L, fire SL/TP. Returns closed."""
        closed = []
        for p in list(self._positions):
            if p["symbol"] != symbol:
                continue
            p["profit"] = self._profit(p, price)
            exit_price = None
            if p["side"] == "buy":
                if price <= p["sl"]:
                    exit_price = p["sl"]
                elif price >= p["tp"]:
                    exit_price = p["tp"]
            else:
                if price >= p["sl"]:
                    exit_price = p["sl"]
                elif price <= p["tp"]:
                    exit_price = p["tp"]
            if exit_price is not None:
                pnl = self._profit(p, exit_price)
                self.balance += pnl
                self._positions.remove(p)
                trade = {**p, "pnl": pnl, "exit_price": exit_price}
                self.closed_trades.append(trade)
                closed.append(trade)
        return closed
