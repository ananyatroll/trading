import asyncio
from pathlib import Path

# --- patch broker_adapter.py ---
adapter_file = Path('core/broker_adapter.py')
code = adapter_file.read_text('utf-8')

new_code = code.replace('''        # Run MT5 synchronous code in executor so we don't block the async loop 
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, lambda: mt5.symbol_select(symbol, True))

        tick = await loop.run_in_executor(None, mt5.symbol_info_tick, symbol)   
        if tick is None:
            raise ValueError(f"Could not fetch tick for {symbol}")

        return {
            'last': tick.last if tick.last else (tick.bid + tick.ask) / 2,      
            'bid': tick.bid,
            'ask': tick.ask,
            'quoteVolume': tick.volume
        }''', '''        # Run MT5 synchronous code in executor so we don't block the async loop 
        loop = asyncio.get_event_loop()
        
        def try_select(sym):
            if mt5.symbol_select(sym, True): return sym
            if not sym.endswith('m') and mt5.symbol_select(sym + 'm', True): return sym + 'm'
            if sym.endswith('m') and mt5.symbol_select(sym[:-1], True): return sym[:-1]
            if mt5.symbol_select(sym + 'c', True): return sym + 'c'
            return None
            
        real_symbol = await loop.run_in_executor(None, try_select, symbol)
        if not real_symbol:
            raise ValueError(f"Could not select symbol {symbol} in MT5 (Check your Exness suffix like 'm' or 'c')")

        tick = await loop.run_in_executor(None, mt5.symbol_info_tick, real_symbol)
        if tick is None:
            raise ValueError(f"Could not fetch tick for {real_symbol} (Market might be closed)")

        return {
            'last': tick.last if tick.last else (tick.bid + tick.ask) / 2,      
            'bid': tick.bid,
            'ask': tick.ask,
            'quoteVolume': tick.volume,
            'real_symbol': real_symbol
        }''')
adapter_file.write_text(new_code, 'utf-8')


# --- patch engine.py ---
engine_file = Path('core/engine.py')
code = engine_file.read_text('utf-8')

new_code = code.replace('''                context = {
                    "symbol": symbol,
                    "last_price": ticker['last'],
                    "volume": ticker['quoteVolume'],
                    "bid": ticker['bid'],
                    "ask": ticker['ask']
                }''', '''                actual_sym = ticker.get('real_symbol', symbol)
                context = {
                    "symbol": actual_sym,
                    "last_price": ticker['last'],
                    "volume": ticker['quoteVolume'],
                    "bid": ticker['bid'],
                    "ask": ticker['ask']
                }''')
new_code = new_code.replace('''                # Update order open state
                self.open_positions[symbol] = {''', '''                # Update order open state
                self.open_positions[actual_sym] = {''')
new_code = new_code.replace('''                await self.broker.execute_order(symbol,''', '''                await self.broker.execute_order(actual_sym,''')
engine_file.write_text(new_code, 'utf-8')
print("Patched!")
