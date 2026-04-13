import MetaTrader5 as mt5
import concurrent.futures
import asyncio
from config import settings
from utils.logger import logger

class BrokerAdapter:
    def __init__(self):
        self.initialized = False
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

    def _exec_mt5(self, func, *args, **kwargs):
        return func(*args, **kwargs)

    async def _ensure_initialized(self):
        if not self.initialized:
            success = await self._init_mt5()
            if not success:
                raise ValueError(f"Could not initialize MT5 session. Error: {mt5.last_error()}")

    async def _init_mt5(self):
        if not self.initialized:
            loop = asyncio.get_event_loop()

            def _connect():
                login_kwargs = {}
                if settings.EXNESS_LOGIN:
                    login_kwargs = {
                        "login": int(settings.EXNESS_LOGIN),
                        "password": settings.EXNESS_PASSWORD,
                        "server": settings.EXNESS_SERVER
                    }
                if not mt5.initialize(**login_kwargs):
                    return False, f"MT5 initialize failed, error code: {mt5.last_error()}"
                return True, "Success"

            success, err_msg = await loop.run_in_executor(self.executor, _connect)
            
            if not success:
                logger.error(err_msg)
                return False
            self.initialized = True
        return True

    async def _resolve_symbol(self, symbol: str):
        await self._ensure_initialized()
        loop = asyncio.get_event_loop()

        def try_select(sym):
            if mt5.symbol_select(sym, True):
                return sym
            if not sym.endswith('m') and mt5.symbol_select(sym + 'm', True):
                return sym + 'm'
            if sym.endswith('m') and mt5.symbol_select(sym[:-1], True):
                return sym[:-1]
            if mt5.symbol_select(sym + 'c', True):
                return sym + 'c'
            return None

        return await loop.run_in_executor(self.executor, self._exec_mt5, try_select, symbol)

    async def fetch_ticker(self, symbol: str):
        # Run MT5 synchronous code in executor so we don't block the async loop
        loop = asyncio.get_event_loop()

        real_symbol = await self._resolve_symbol(symbol)
        if not real_symbol:
            raise ValueError(f"Could not select symbol '{symbol}' in MT5 (Market might be closed or invalid pair)")

        tick = await loop.run_in_executor(self.executor, self._exec_mt5, mt5.symbol_info_tick, real_symbol)
        if tick is None:
            raise ValueError(f"Could not fetch tick for '{real_symbol}' (Market might be closed right now)")

        return {
            'last': tick.last if tick.last else (tick.bid + tick.ask) / 2,      
            'bid': tick.bid,
            'ask': tick.ask,
            'quoteVolume': tick.volume,
            'real_symbol': real_symbol
        }

    async def fetch_candles(self, symbol: str, timeframe: str = "M5", bars: int = 150):
        real_symbol = await self._resolve_symbol(symbol)
        if not real_symbol:
            raise ValueError(f"Could not select symbol '{symbol}' to fetch candles")

        tf_map = {
            "M1": mt5.TIMEFRAME_M1,
            "M5": mt5.TIMEFRAME_M5,
            "M15": mt5.TIMEFRAME_M15,
            "M30": mt5.TIMEFRAME_M30,
            "H1": mt5.TIMEFRAME_H1,
            "H4": mt5.TIMEFRAME_H4,
            "D1": mt5.TIMEFRAME_D1,
        }
        tf = tf_map.get((timeframe or "M5").upper(), mt5.TIMEFRAME_M5)

        loop = asyncio.get_event_loop()
        rates = await loop.run_in_executor(
            self.executor,
            self._exec_mt5,
            mt5.copy_rates_from_pos,
            real_symbol,
            tf,
            0,
            max(60, int(bars)),
        )

        if rates is None or len(rates) == 0:
            raise ValueError(f"Could not fetch candles for '{real_symbol}'. Error: {mt5.last_error()}")

        candles = []
        for r in rates:
            candles.append({
                "time": int(r["time"]),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": float(r["tick_volume"]),
                "symbol": real_symbol,
            })

        return candles

    async def fetch_balance(self):
        await self._ensure_initialized()
        loop = asyncio.get_event_loop()
        account_info = await loop.run_in_executor(self.executor, self._exec_mt5, mt5.account_info)
        
        if account_info is None:
            raise ValueError(f"Could not fetch MT5 account info. Error: {mt5.last_error()}")
            
        return {
            'USDT': {'free': account_info.margin_free},
            'total': {'USD': account_info.balance}
        }

    async def execute_order(self, symbol: str, side: str, amount: float, price: float, tp: float, sl: float):
        if settings.DRY_RUN:
            logger.info(f"[DRY RUN] Would execute {side} {amount} {symbol} @ {price} | TP: {tp} | SL: {sl}")
            return {"status": "dry_run", "symbol": symbol, "side": side, "amount": amount}

        await self._ensure_initialized()

        terminal_info = mt5.terminal_info()
        if not terminal_info:
            reason = f"Could not read MT5 terminal info. Error: {mt5.last_error()}"
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        if not terminal_info.trade_allowed:
            reason = (
                "MT5 AutoTrading is disabled in terminal. Turn ON the AutoTrading button (top toolbar) and retry."
            )
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        if terminal_info.tradeapi_disabled:
            reason = (
                "MT5 Python API trading is disabled. In MT5 go to Tools > Options > Expert Advisors and"
                " uncheck 'Disable automated trading via external Python API'."
            )
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        account_info = mt5.account_info()
        if not account_info:
            reason = f"Could not read MT5 account info before trading. Error: {mt5.last_error()}"
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        if not account_info.trade_allowed or not account_info.trade_expert:
            reason = (
                "Trading is not allowed for this account/session (trade_allowed/trade_expert is false)."
            )
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        # Select symbol
        selected = mt5.symbol_select(symbol, True)
        if not selected:
            reason = f"Could not select symbol {symbol} for execution. Error: {mt5.last_error()}"
            logger.error(reason)
            return {"status": "failed", "reason": reason}
        
        sym_info = mt5.symbol_info(symbol)
        
        if not sym_info:
            reason = f"Symbol {symbol} not found."
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        tick = mt5.symbol_info_tick(symbol)
        if not tick:
            reason = f"Could not read tick for {symbol} before execution. Error: {mt5.last_error()}"
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        # Adjust volume size according to Exness Lot Step
        step = sym_info.volume_step
        min_vol = sym_info.volume_min
        
        # Round the lot size to nearest step
        clean_amount = round(amount / step) * step
        clean_amount = max(clean_amount, min_vol) # Ensure above minimum volume

        order_type = mt5.ORDER_TYPE_BUY if side == 'buy' else mt5.ORDER_TYPE_SELL
        execution_price = tick.ask if side == 'buy' else tick.bid
        
        # Build the MT5 explicit deal request
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": float(clean_amount),
            "type": order_type,
            "price": float(execution_price),
            "sl": float(sl),
            "tp": float(tp),
            "deviation": 20,
            "magic": 234000,
            "comment": "Bot trade",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        
        # Send order
        result = mt5.order_send(request)

        if result is None:
            reason = f"MT5 Order failed. Error: {mt5.last_error()}"
            logger.error(reason)
            return {"status": "failed", "reason": reason}

        if result.retcode != mt5.TRADE_RETCODE_DONE:
            reason = f"MT5 Order failed. Retcode: {result.retcode}. Comment: {result.comment}"
            logger.error(reason)
            return {"status": "failed", "reason": reason}
        
        logger.success(f"Order executed: Ticket {result.order}")
        return {"id": result.order, "status": "executed"}

    async def close(self):
        if self.initialized:
            mt5.shutdown()
            self.initialized = False