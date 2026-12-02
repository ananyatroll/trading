"""
Trading engine — orchestrates strategy, risk, broker and position care.

Professional behaviours v1 did not have:
  * Positions are read from the BROKER every cycle (never trusted to RAM),
    so a restart, a manual trade, or a TP/SL hit is always seen correctly.
  * Open positions are actively managed: break-even at +1R, ATR trailing
    after +1.5R.
  * One position per symbol, global position cap, per-symbol cooldown
    after a loss, consecutive-loss halt, daily/weekly/drawdown halts —
    all persisted to disk.
  * Every decision is journaled to state/trade_journal.jsonl.
"""
import asyncio

from config import settings
from core.ensemble import Ensemble
from core.risk_manager import RiskManager
from core.state import BotState, journal
from core.strategy import ConfluenceStrategy
from utils.logger import logger


class TradingEngine:
    def __init__(self, broker, reviewer, notify):
        self.broker = broker
        self.reviewer = reviewer
        self.notify = notify  # async callable(str)
        self.strategy = ConfluenceStrategy()
        self.ensemble = Ensemble()
        self.risk = RiskManager()
        self.state = BotState()
        self.is_running = False
        self._task = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()

    # ---------- lifecycle ----------
    def start_background(self, app) -> bool:
        if self._task and not self._task.done():
            return False
        self._task = app.create_task(self.run())
        return True

    async def run(self):
        if self.is_running:
            return
        self.is_running = True
        self._stop.clear()
        logger.info("Engine started.")
        try:
            while not self._stop.is_set():
                async with self._lock:
                    await self.scan_once()
                try:
                    await asyncio.wait_for(self._stop.wait(),
                                           timeout=max(10, int(settings.SCAN_INTERVAL_SECONDS)))
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            pass
        finally:
            self.is_running = False
            await self.broker.close()
            await self.reviewer.close()

    def stop(self):
        self._stop.set()
        if self._task and not self._task.done():
            self._task.cancel()

    # ---------- position care ----------
    async def _manage_positions(self, positions: list[dict]):
        for p in positions:
            try:
                inst = await self.broker.get_instrument(p["symbol"])
                price = inst.get("bid") if p["side"] in ("buy", "long") else inst.get("ask")
                if not price:
                    continue
                entry, sl = p["open_price"], p["sl"]
                risk = abs(entry - sl) if sl else 0
                if risk <= 0:
                    continue
                is_long = p["side"] in ("buy", "long")
                profit_r = ((price - entry) if is_long else (entry - price)) / risk

                new_sl = None
                if profit_r >= settings.TRAIL_START_R and p.get("atr"):
                    trail = price - p["atr"] * 1.2 if is_long else price + p["atr"] * 1.2
                    if (is_long and trail > sl) or (not is_long and trail < sl):
                        new_sl = trail
                elif profit_r >= settings.BREAKEVEN_AT_R:
                    be = entry * (1.0002 if is_long else 0.9998)
                    if (is_long and be > sl) or (not is_long and be < sl):
                        new_sl = be
                if new_sl:
                    await self.broker.modify_position(p["id"], sl=round(new_sl, inst.get("digits", 5)))
                    journal({"event": "modify_sl", "symbol": p["symbol"], "position": p["id"],
                             "new_sl": new_sl, "profit_r": round(profit_r, 2)})
            except Exception as e:
                logger.warning(f"Position care failed for {p.get('symbol')}: {e}")

    # ---------- main scan ----------
    async def scan_once(self):
        account = await self.broker.get_account()
        equity = account["equity"]
        self.state.roll_periods(equity)

        positions = await self.broker.get_positions()
        await self._manage_positions(positions)

        if self.state.data["halted"]:
            return
        ok, why = self.risk.check_loss_limits(
            self.state.daily_pnl_pct(equity), self.state.weekly_pnl_pct(equity),
            self.state.drawdown_pct(equity), self.state.data["consecutive_losses"])
        if not ok:
            self.state.halt(why if "consecutive" in why else why)
            await self.notify(f"⛔ Trading halted: {why}")
            journal({"event": "halt", "reason": why})
            return
        if len(positions) >= int(settings.MAX_OPEN_POSITIONS):
            return
        held = {p["symbol"] for p in positions}

        for symbol in settings.scan_symbols:
            if symbol in held or self.state.is_benched(symbol):
                continue
            try:
                await self._scan_symbol(symbol, account, positions)
            except Exception as e:
                logger.error(f"Scan failed for {symbol}: {e}")
            if len(await self.broker.get_positions()) >= int(settings.MAX_OPEN_POSITIONS):
                break

    async def _scan_symbol(self, symbol, account, positions):
        inst = await self.broker.get_instrument(symbol)
        if inst.get("spread_pct", 0) > settings.MAX_SPREAD_PCT:
            return
        primary = await self.broker.get_candles(symbol, settings.PRIMARY_TIMEFRAME, 260)
        confirm = await self.broker.get_candles(symbol, settings.CONFIRM_TIMEFRAME, 260)
        if not primary or not confirm:
            return
        last = primary[-1]["close"]
        if settings.USE_ENSEMBLE:
            signal = self.ensemble.analyse(symbol, primary, confirm, last)
        else:
            signal = self.strategy.analyse(symbol, primary, confirm, last)
        if not signal:
            return
        signal.meta["atr"] = signal.atr

        context = {"symbol": symbol, "last_price": last,
                   "spread_pct": inst.get("spread_pct"), "score": signal.score,
                   "meta": signal.meta}
        review = await self.reviewer.review(signal, context)
        journal({"event": "signal", "symbol": symbol, "direction": signal.direction,
                 "score": signal.score, "review": review})
        if not review["approve"] or (not review["skipped"] and review["confidence"] < settings.AI_MIN_CONFIDENCE):
            await self.notify(f"🛑 Qwen vetoed {symbol} {signal.direction.upper()}: {review['reason']}")
            return

        lots = self.risk.position_size_lots(account["balance"], signal, inst)
        if lots <= 0:
            return
        order = await self.broker.open_position(
            symbol, "buy" if signal.direction == "long" else "sell",
            lots, signal.sl, signal.tp, comment="qwen-trading-bot")
        if order.get("status") in ("executed", "dry_run"):
            mode = "PAPER" if settings.DRY_RUN else "LIVE"
            await self.notify(
                f"📈 **{mode} TRADE — {symbol}**\n"
                f"Side: {signal.direction.upper()}  Size: {lots} lots\n"
                f"Entry: {signal.entry_price}  SL: {signal.sl}  TP: {signal.tp}\n"
                f"Score: {signal.score}/100  R:R {signal.risk_reward():.2f}\n"
                f"Why: {signal.rationale}\nAI review: {review['reason']}")
            journal({"event": "open", "symbol": symbol, "lots": lots,
                     "signal": signal.__dict__, "order": str(order)})
        else:
            await self.notify(f"❌ Order failed for {symbol}: {order.get('reason', order)}")
