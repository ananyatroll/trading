import asyncio
from datetime import date
from core.broker_adapter import BrokerAdapter
from ai.gemini_client import GeminiAnalyzer
from core.signal_parser import parse_signal, TradeSignal
from core.risk_manager import RiskManager
from utils.logger import logger
from config import settings
from tradingview_ta import TA_Handler, Interval, Exchange

class TradingEngine:
    def __init__(self, telegram_bot):
        self.broker = BrokerAdapter()
        self.ai = GeminiAnalyzer()
        self.risk_manager = RiskManager()
        self.telegram = telegram_bot
        self.is_running = False
        self._task = None
        self._stop_event = asyncio.Event()
        self._scan_lock = asyncio.Lock()
        self.daily_pnl = 0.0
        self.weekly_pnl = 0.0
        self.monthly_pnl = 0.0
        self._daily_key = None
        self._weekly_key = None
        self._monthly_key = None
        self._daily_start_balance = None
        self._weekly_start_balance = None
        self._monthly_start_balance = None
        self.open_positions = {}
        self._last_ai_error_notified = {}
        self.active_symbols = list(settings.scan_symbols)
        self._scan_cycle_count = 0
        self._tv_cache = {}
        self._tv_cache_ttl_sec = 300
        self._tv_disabled_until = 0.0

    def _ema(self, values, period: int):
        if len(values) < period:
            return None
        ema = sum(values[:period]) / period
        alpha = 2 / (period + 1)
        for price in values[period:]:
            ema = (price * alpha) + (ema * (1 - alpha))
        return ema

    def _rsi(self, closes, period: int = 14):
        if len(closes) < period + 1:
            return None

        gains = []
        losses = []
        for i in range(1, period + 1):
            diff = closes[i] - closes[i - 1]
            gains.append(max(diff, 0.0))
            losses.append(abs(min(diff, 0.0)))

        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period

        for i in range(period + 1, len(closes)):
            diff = closes[i] - closes[i - 1]
            gain = max(diff, 0.0)
            loss = abs(min(diff, 0.0))
            avg_gain = ((avg_gain * (period - 1)) + gain) / period
            avg_loss = ((avg_loss * (period - 1)) + loss) / period

        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100 - (100 / (1 + rs))

    def _atr(self, highs, lows, closes, period: int = 14):
        if len(closes) < period + 1:
            return None

        true_ranges = []
        for i in range(1, len(closes)):
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
            true_ranges.append(tr)

        if len(true_ranges) < period:
            return None
        return sum(true_ranges[-period:]) / period

    def _compute_local_research(self, candles: list[dict]):
        closes = [float(c["close"]) for c in candles]
        highs = [float(c["high"]) for c in candles]
        lows = [float(c["low"]) for c in candles]

        ema_fast = self._ema(closes, 20)
        ema_slow = self._ema(closes, 50)
        rsi = self._rsi(closes, 14)
        atr = self._atr(highs, lows, closes, 14)

        if ema_fast is None or ema_slow is None or rsi is None or atr is None:
            return None

        trend = "long" if ema_fast >= ema_slow else "short"
        macd_bias = ema_fast - ema_slow

        return {
            "trend": trend,
            "ema_fast": round(ema_fast, 6),
            "ema_slow": round(ema_slow, 6),
            "macd_bias": round(macd_bias, 6),
            "rsi": round(rsi, 2),
            "atr": round(atr, 6),
        }

    def _map_tradingview_symbol(self, symbol: str):
        raw = symbol.strip()
        if raw.endswith("m") or raw.endswith("c"):
            raw = raw[:-1]
        base = raw.upper()

        if base == "BTCUSD":
            return "BTCUSDT", "BINANCE", "crypto"
        if base == "ETHUSD":
            return "ETHUSDT", "BINANCE", "crypto"
        if base == "XAUUSD":
            return "XAUUSD", "OANDA", "forex"
        return base, "FX_IDC", "forex"

    def start_background(self, app) -> bool:
        if self._task and not self._task.done():
            return False
        self._task = app.create_task(self.start())
        return True

    def trigger_scan(self, app) -> bool:
        if not self.is_running:
            return False
        app.create_task(self._run_iteration_guarded())
        return True

    async def _run_iteration_guarded(self):
        async with self._scan_lock:
            await self._loop_iteration()

    async def start(self):
        if self.is_running:
            logger.info("Start requested but engine is already running.")
            return

        self.is_running = True
        self._stop_event.clear()
        logger.info("Trading engine started.")

        try:
            while self.is_running and not self._stop_event.is_set():
                await self._run_iteration_guarded()

                # Wait based on configured interval, but wake immediately when stop is requested.
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=max(5, int(settings.SCAN_INTERVAL_SECONDS)))
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            logger.info("Engine task cancelled.")
        finally:
            self.is_running = False
            self._task = None
            await self.broker.close()
            await self.ai.close()

    def stop(self):
        self.is_running = False
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
        logger.info("Trading engine stopped.")

    def _build_tradingview_fallback_signal(self, context: dict):
        tv_summary = context.get("tradingview_recommendation") or {}
        rec = str(tv_summary.get("RECOMMENDATION", "")).upper()
        if rec not in {"BUY", "STRONG_BUY", "SELL", "STRONG_SELL"}:
            return None

        direction = "long" if "BUY" in rec else "short"
        last_price = float(context["last_price"])
        buy_votes = int(tv_summary.get("BUY", 0))
        sell_votes = int(tv_summary.get("SELL", 0))
        neutral_votes = int(tv_summary.get("NEUTRAL", 0))
        total_votes = max(1, buy_votes + sell_votes + neutral_votes)
        aligned_votes = buy_votes if direction == "long" else sell_votes
        confidence = max(0.70, min(0.95, aligned_votes / total_votes))

        # Conservative fallback risk profile: ~0.5% SL and ~1.0% TP.
        sl_pct = 0.005
        tp_pct = 0.01
        if direction == "long":
            sl = last_price * (1 - sl_pct)
            tp = last_price * (1 + tp_pct)
        else:
            sl = last_price * (1 + sl_pct)
            tp = last_price * (1 - tp_pct)

        return {
            "asset": context["symbol"],
            "direction": direction,
            "entry_price": last_price,
            "tp": round(tp, 5),
            "sl": round(sl, 5),
            "confidence": round(confidence, 2),
            "rationale": f"TradingView fallback signal: {rec} (BUY={buy_votes}, SELL={sell_votes}, NEUTRAL={neutral_votes})"
        }

    def _build_local_fallback_signal(self, context: dict):
        local = context.get("local_research") or {}
        trend = str(local.get("trend", "")).lower()
        rsi = local.get("rsi")
        atr = local.get("atr")
        macd_bias = local.get("macd_bias")

        if trend not in {"long", "short"}:
            return None
        if rsi is None or atr is None or macd_bias is None:
            return None

        if trend == "long" and (rsi < 48 or rsi > 70 or macd_bias <= 0):
            return None
        if trend == "short" and (rsi < 30 or rsi > 55 or macd_bias >= 0):
            return None

        last_price = float(context["last_price"])
        sl_distance = max(float(atr) * 1.2, last_price * 0.003)
        rr_target = max(float(settings.MIN_RISK_REWARD_RATIO), 1.8)

        if trend == "long":
            sl = last_price - sl_distance
            tp = last_price + (sl_distance * rr_target)
        else:
            sl = last_price + sl_distance
            tp = last_price - (sl_distance * rr_target)

        confidence = 0.72
        if trend == "long":
            confidence += min(0.18, max(0.0, (rsi - 50) / 100))
        else:
            confidence += min(0.18, max(0.0, (50 - rsi) / 100))
        confidence = max(0.70, min(0.90, confidence))

        return {
            "asset": context["symbol"],
            "direction": trend,
            "entry_price": last_price,
            "tp": round(tp, 5),
            "sl": round(sl, 5),
            "confidence": round(confidence, 2),
            "rationale": (
                f"Local quant fallback: trend={trend.upper()}, RSI={rsi}, "
                f"EMA20={local.get('ema_fast')}, EMA50={local.get('ema_slow')}, ATR={atr}"
            )
        }

    def _update_loss_trackers(self, current_balance: float):
        today = date.today()
        weekly_key = (today.isocalendar().year, today.isocalendar().week)
        monthly_key = (today.year, today.month)

        if self._daily_key != today:
            self._daily_key = today
            self._daily_start_balance = current_balance
        if self._weekly_key != weekly_key:
            self._weekly_key = weekly_key
            self._weekly_start_balance = current_balance
        if self._monthly_key != monthly_key:
            self._monthly_key = monthly_key
            self._monthly_start_balance = current_balance

        if self._daily_start_balance is not None:
            self.daily_pnl = current_balance - self._daily_start_balance
        if self._weekly_start_balance is not None:
            self.weekly_pnl = current_balance - self._weekly_start_balance
        if self._monthly_start_balance is not None:
            self.monthly_pnl = current_balance - self._monthly_start_balance

    async def _loop_iteration(self):
        symbols = list(getattr(self, 'active_symbols', None) or settings.scan_symbols)
        self._scan_cycle_count += 1

        # Heartbeat every 10 cycles to avoid chat spam when interval is short.
        if self._scan_cycle_count == 1 or self._scan_cycle_count % 10 == 0:
            await self.telegram.send_message(
                f"🔍 **Autonomous scan running**\n"
                f"Pairs: {len(symbols)}\n"
                f"Interval: {int(settings.SCAN_INTERVAL_SECONDS)}s"
            )
        
        # Ensure Exness connection is authenticated if running for first time
        if not hasattr(self.broker, 'initialized') or not self.broker.initialized:
            success = await self.broker._init_mt5()
            if not success:
                logger.error("Engine failed to init MT5 Broker")
                await self.telegram.send_message("⚠️ Failed to connect to Exness MT5 Terminal.")
                return

        for symbol in symbols:
            try:
                ticker = await self.broker.fetch_ticker(symbol)
                actual_sym = ticker.get('real_symbol', symbol)
                context = {
                    "symbol": actual_sym,
                    "last_price": ticker['last'],
                    "volume": ticker['quoteVolume'],
                    "bid": ticker['bid'],
                    "ask": ticker['ask']
                }

                try:
                    candles = await self.broker.fetch_candles(actual_sym, timeframe="M5", bars=180)
                    local_research = self._compute_local_research(candles)
                    if local_research:
                        context["local_research"] = local_research
                except Exception as local_err:
                    logger.warning(f"Failed local research prep for {actual_sym}: {local_err}")

                # Fetch TradingView data
                now = asyncio.get_running_loop().time()
                if now >= self._tv_disabled_until:
                    try:
                        tv_symbol, tv_exchange, tv_screener = self._map_tradingview_symbol(actual_sym)
                        cache_key = f"{tv_exchange}:{tv_screener}:{tv_symbol}"
                        cached = self._tv_cache.get(cache_key)

                        if cached and (now - cached["ts"]) < self._tv_cache_ttl_sec:
                            context["tradingview_recommendation"] = cached["summary"]
                            context["tradingview_indicators"] = cached["indicators"]
                        else:
                            handler = TA_Handler(
                                symbol=tv_symbol,
                                exchange=tv_exchange,
                                screener=tv_screener,
                                interval=Interval.INTERVAL_1_HOUR,
                                timeout=10
                            )
                            analysis = await asyncio.get_event_loop().run_in_executor(None, handler.get_analysis)
                            context["tradingview_recommendation"] = analysis.summary
                            context["tradingview_indicators"] = analysis.indicators
                            self._tv_cache[cache_key] = {
                                "ts": now,
                                "summary": analysis.summary,
                                "indicators": analysis.indicators,
                            }
                    except Exception as tv_err:
                        logger.warning(f"Failed to fetch TradingView data for {symbol}: {tv_err}")
                        if "HTTP status code: 429" in str(tv_err):
                            self._tv_disabled_until = now + 600
                
                
                raw_signal = await self.ai.analyze_market(context)
                signal = parse_signal(raw_signal)

                if signal:
                    # Added the ability to list signals and their certainty percent even if we do not trade them
                    if signal.direction == "neutral" or signal.confidence < settings.MIN_CONFIDENCE_TO_TRADE:
                        percent = int(signal.confidence * 100)
                        min_percent = int(settings.MIN_CONFIDENCE_TO_TRADE * 100)
                        await self.telegram.send_message(f"ℹ️ **Market Analysis ({actual_sym})**\n\nAI Direction: {signal.direction.upper()}\nCertainty Rate: {percent}%\nRationale: {signal.rationale}\n\n*Target Confidence ({min_percent}%) not met to execute a trade.*")
                    else:
                        await self._execute_signal(signal, context)
                else:
                    logger.warning(f"Could not generate a structured signal for {actual_sym}.")
                    ai_err = self.ai.last_error.get(actual_sym) or self.ai.last_error.get(symbol)
                    fallback_source = None
                    fallback_raw = self._build_tradingview_fallback_signal(context)
                    if fallback_raw:
                        fallback_source = "TradingView"
                    else:
                        fallback_raw = self._build_local_fallback_signal(context)
                        if fallback_raw:
                            fallback_source = "Local Quant"
                    fallback_signal = parse_signal(fallback_raw) if fallback_raw else None
                    if fallback_signal:
                        await self.telegram.send_message(
                            f"🛟 **Using {fallback_source or 'fallback'} ({actual_sym})**\n"
                            f"Direction: {fallback_signal.direction.upper()}\n"
                            f"Confidence: {int(fallback_signal.confidence * 100)}%"
                        )
                        if fallback_signal.confidence >= settings.MIN_CONFIDENCE_TO_TRADE and fallback_signal.direction != "neutral":
                            await self._execute_signal(fallback_signal, context)
                        else:
                            await self.telegram.send_message(
                                f"ℹ️ **Fallback Analysis ({actual_sym})**\n"
                                f"Confidence below threshold or neutral direction."
                            )
                    elif ai_err:
                        # Notify only when the error message changes, to avoid flooding chat.
                        if self._last_ai_error_notified.get(actual_sym) != ai_err:
                            self._last_ai_error_notified[actual_sym] = ai_err
                            await self.telegram.send_message(
                                f"⚠️ **AI request failed ({actual_sym})**\n`{ai_err}`\n\n"
                                f"Check DeepSeek DNS/network access and API key validity."
                            )

            except Exception as e:
                logger.error(f"Error in execution loop for {symbol}: {e}")
                err_msg = str(e)
                if "Market might be closed" not in err_msg:
                    await self.telegram.send_message(f"⚠️ **Engine Error ({symbol}):** {e}")

    async def _execute_signal(self, signal: TradeSignal, market_context: dict | None = None):
        max_positions = min(int(settings.MAX_OPEN_POSITIONS), 10)
        if len(self.open_positions) >= max_positions:
            logger.info(f"Max open positions reached ({max_positions}). Ignoring signal.")
            await self.telegram.send_message(
                f"⚠️ Trade skipped for {signal.asset}: max open positions reached ({max_positions})."
            )
            return

        if settings.DRY_RUN:
            usdt_balance = 10000.0  # Fallback balance for paper trading
            logger.info("Using simulated balance of 10000.0 USDT")
        else:
            try:
                balance_info = await self.broker.fetch_balance()
                usdt_balance = balance_info.get('USDT', {}).get('free', 0.0)
            except Exception as e:
                await self.telegram.send_message(f"⚠️ **Balance fetch failed:** {e}")
                return
            
            if usdt_balance <= 0:
                logger.warning("Insufficient actual balance.")
                await self.telegram.send_message("⚠️ Insufficient balance to execute live trade!")
                return

        self._update_loss_trackers(usdt_balance)

        limits_ok, limits_msg = self.risk_manager.check_loss_limits(
            self.daily_pnl, self.weekly_pnl, self.monthly_pnl, usdt_balance
        )
        if not limits_ok:
            await self.telegram.send_message(f"⛔ Trade blocked for {signal.asset}: {limits_msg}")
            return

        size = self.risk_manager.calculate_position_size(usdt_balance, signal.entry_price, signal.sl)
        if size <= 0:
            await self.telegram.send_message(
                f"⚠️ Trade skipped for {signal.asset}: calculated position size is 0."
            )
            return
        
        # Verify liquidity & spread
        ticker = await self.broker.fetch_ticker(signal.asset)
        spread = (ticker['ask'] - ticker['bid']) / ticker['bid'] * 100
        if spread > settings.MAX_SPREAD_PCT:
            logger.warning(f"Spread too wide ({spread:.2f}%). Execution skipped.")
            await self.telegram.send_message(
                f"⚠️ Trade skipped for {signal.asset}: spread too wide ({spread:.2f}%)."
            )
            return

        research = self.risk_manager.validate_research(signal, market_context or {}, spread)
        if not research["approved"]:
            logger.info(
                f"Research gate rejected {signal.asset}: score={research['score_pct']}% "
                f"rr={research['risk_reward']} checks={research['checks']}"
            )
            reasons = research.get("reasons", [])[:3]
            reasons_block = "\n".join([f"- {r}" for r in reasons]) if reasons else "- Missing research criteria."
            await self.telegram.send_message(
                f"📚 **Research Gate Rejected ({signal.asset})**\n"
                f"Score: {research['score_pct']}% (required: {settings.RESEARCH_PASS_SCORE_PCT}%)\n"
                f"R:R: {research['risk_reward']}\n"
                f"Checks: {research['checks']}\n"
                f"Reasons:\n{reasons_block}"
            )
            return

        logger.info(
            f"Research gate passed {signal.asset}: score={research['score_pct']}% "
            f"rr={research['risk_reward']} checks={research['checks']}"
        )

        side = 'buy' if signal.direction == 'long' else 'sell'
        order = await self.broker.execute_order(
            signal.asset, side, size, signal.entry_price, signal.tp, signal.sl
        )

        percent = int(signal.confidence * 100)
        if not order:
            await self.telegram.send_message(
                f"❌ Trade failed for {signal.asset}: broker returned no response."
            )
            return

        status = order.get("status")
        if status == "executed":
            self.open_positions[signal.asset] = {'side': side, 'size': size, 'entry': signal.entry_price}
            ticket_line = f"\nTicket: {order.get('id')}" if order.get("id") else ""
            msg = (
                f"📉 **TRADE EXECUTED (LIVE)** 📈\n\n"
                f"Asset: {signal.asset}\n"
                f"Side: {side.upper()}\n"
                f"Size: {size:.4f}\n"
                f"Entry: {signal.entry_price}{ticket_line}\n\n"
                f"🛑 **Stop Loss Added:** {signal.sl}\n"
                f"💰 **Take Profit Added:** {signal.tp}\n\n"
                f"🤖 **AI Certainty:** {percent}%\n"
                f"Rationale: {signal.rationale}"
            )
            await self.telegram.send_message(msg)
            return

        if status == "dry_run":
            msg = (
                f"🧪 **PAPER TRADE ONLY (DRY RUN)**\n\n"
                f"Asset: {signal.asset}\n"
                f"Side: {side.upper()}\n"
                f"Size: {size:.4f}\n"
                f"Entry: {signal.entry_price}\n\n"
                f"🛑 Simulated SL: {signal.sl}\n"
                f"💰 Simulated TP: {signal.tp}\n\n"
                f"🤖 Confidence: {percent}%\n"
                f"Rationale: {signal.rationale}\n\n"
                f"No order was sent to MT5."
            )
            await self.telegram.send_message(msg)
            return

        await self.telegram.send_message(
            f"❌ Trade failed for {signal.asset}: {order.get('reason', 'unknown broker error')}\n\n"
            f"If this mentions AutoTrading, enable AutoTrading in MT5 terminal first."
        )