import json
import asyncio
import aiohttp
import socket
from aiohttp.resolver import AsyncResolver
from utils.logger import logger
from config import settings

class GeminiAnalyzer:
    def __init__(self):
        self.deepseek_model = "deepseek-chat"
        self.prompt_template = """
        You are an expert quantitative trader. Analyze the following market data and provide a trading signal.

        Mandatory risk and management framework:
        - Preserve capital first. Survival is more important than profit.
        - Always use a risk-first approach and keep per-trade risk conservative.
        - Prefer consistency over aggressive returns.
        - Avoid emotional or impulsive trades.
        - Never suggest martingale, revenge trading, or stop-loss removal.

        Mandatory pre-trade research checklist:
        - Confirm direction with multiple inputs (price, trend, and indicators from provided context).
        - Require clear stop loss and take profit with minimum 1:1.5 risk/reward.
        - Require confidence >= 0.75 for non-neutral signals.
        - If evidence is weak, conflicting, or missing, return a neutral signal.

        Output discipline:
        - Keep rationale concise and specific to provided data.
        - Mention key technical reasons and risk/reward quality.
        - If returning neutral, explain which checklist items failed.

        Market Data: {market_context}
        
        You must output ONLY valid JSON matching this exact schema:
        {{
            "asset": "{symbol}",
            "direction": "long", // or "short", "neutral"
            "entry_price": 65000.0,
            "tp": 67000.0,
            "sl": 64000.0,
            "confidence": 0.85,
            "rationale": "Strong support bounce with RSI divergence."
        }}
        """
        self.cache = {}
        self.last_signal = {}
        self.last_error = {}
        self._session = None
        self._timeout = aiohttp.ClientTimeout(total=30, connect=10)
        self._disabled_until = 0.0
        self._disabled_reason = ""

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            try:
                resolver = AsyncResolver(nameservers=["1.1.1.1", "8.8.8.8"])
                connector = aiohttp.TCPConnector(
                    limit=20,
                    ttl_dns_cache=300,
                    resolver=resolver,
                    family=socket.AF_INET,
                )
            except Exception as e:
                logger.warning(f"DeepSeek resolver fallback to system DNS: {e}")
                connector = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300, family=socket.AF_INET)
            self._session = aiohttp.ClientSession(timeout=self._timeout, connector=connector)
        return self._session

    async def _reset_session(self):
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None
        
    async def _call_deepseek_async(self, prompt: str):
        if not settings.DEEPSEEK_API_KEY:
            raise RuntimeError("DeepSeek API key is missing.")

        session = await self._get_session()
        url = "https://api.deepseek.com/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.DEEPSEEK_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.deepseek_model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}
        }
        async with session.post(url, headers=headers, json=payload) as response:
            if response.status != 200:
                raise Exception(f"DeepSeek API Error: {await response.text()}")
            res_data = await response.json()
            return res_data['choices'][0]['message']['content']

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    async def analyze_market(self, market_context: dict) -> dict | None:
        symbol = market_context.get("symbol", "UNKNOWN")
        context_str = json.dumps(market_context)

        now = asyncio.get_running_loop().time()
        if now < self._disabled_until:
            cooldown = int(self._disabled_until - now)
            self.last_error[symbol] = f"deepseek: temporarily disabled ({self._disabled_reason}) for {cooldown}s"
            return self.last_signal.get(symbol, None)

        if symbol in self.cache and self.cache[symbol]['context'] == context_str:
            return self.cache[symbol]['signal']

        prompt = self.prompt_template.format(market_context=context_str, symbol=symbol)

        max_retries = 3
        for attempt in range(max_retries):
            try:
                raw_text = await self._call_deepseek_async(prompt)

                raw_text = raw_text.strip()
                if raw_text.startswith("```json"):
                    raw_text = raw_text[7:-3].strip()
                elif raw_text.startswith("```"):
                    raw_text = raw_text[3:-3].strip()

                signal_data = json.loads(raw_text)

                self.cache[symbol] = {"context": context_str, "signal": signal_data}
                self.last_signal[symbol] = signal_data
                self.last_error.pop(symbol, None)
                return signal_data

            except Exception as e:
                err_text = str(e)
                self.last_error[symbol] = f"deepseek: {err_text}"
                logger.error(f"AI API error attempt {attempt+1} (deepseek): {err_text}")

                if "Insufficient Balance" in err_text:
                    self._disabled_reason = "insufficient balance"
                    self._disabled_until = asyncio.get_running_loop().time() + 300
                    break

                if "Could not contact DNS servers" in err_text:
                    # Rebuild connector once to refresh resolver/socket state.
                    if attempt < max_retries - 1:
                        await self._reset_session()
                        continue
                    break
                await asyncio.sleep(min(4, 2 ** attempt))

        logger.warning(f"DeepSeek failed for {symbol}, falling back to last valid signal.")
        return self.last_signal.get(symbol, None)
