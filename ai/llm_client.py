"""
LLM reviewer — Qwen by default, DeepSeek as an alternative.

Professional design rule: the LLM does NOT invent trades. The quant
strategy produces a signal that already passed trend, momentum, score,
spread and risk gates. The LLM only reviews that finished signal against
the market context and answers approve / veto with a confidence. If the
LLM is down, unconfigured, or times out, the quant signal stands on its
own — the bot never depends on a chat model to function.
"""
import asyncio
import json

import aiohttp

from config import settings
from utils.logger import logger

PROVIDERS = {
    "qwen": ("QWEN_API_KEY", "QWEN_BASE_URL", "QWEN_MODEL"),
    "deepseek": ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"),
}

PROMPT = """You are the risk reviewer on a professional trading desk.
A quant strategy produced the signal below after passing trend, momentum,
volatility, spread and risk checks. Review it against the market context.

Rules: preserve capital first; never approve martingale / revenge / no-stop
ideas; if the context contradicts the signal, veto it.

Signal: {signal}
Market context: {context}

Reply with ONLY this JSON:
{{"approve": true, "confidence": 0.82, "reason": "one short sentence"}}"""


class LLMReviewer:
    def __init__(self):
        self.provider = (settings.AI_PROVIDER or "none").lower()
        self._session: aiohttp.ClientSession | None = None
        self.last_error = ""

    def _cfg(self):
        keys = PROVIDERS.get(self.provider)
        if not keys:
            return None
        key, base, model = (getattr(settings, k) for k in keys)
        return key, base, model

    async def review(self, signal, context: dict) -> dict:
        """Returns {approve, confidence, reason, skipped}."""
        if not settings.AI_ENABLED or self.provider == "none":
            return {"approve": True, "confidence": 1.0, "reason": "AI review disabled", "skipped": True}
        cfg = self._cfg()
        if not cfg or not cfg[0]:
            return {"approve": True, "confidence": 1.0, "reason": f"no {self.provider} key set", "skipped": True}
        key, base, model = cfg
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25))
        sig = {"asset": signal.asset, "direction": signal.direction,
               "entry": signal.entry_price, "tp": signal.tp, "sl": signal.sl,
               "score": signal.score, "rationale": signal.rationale}
        prompt = PROMPT.format(signal=json.dumps(sig), context=json.dumps(context)[:3000])
        try:
            async with self._session.post(
                base.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      "response_format": {"type": "json_object"}},
            ) as r:
                if r.status != 200:
                    raise RuntimeError(f"{self.provider} API {r.status}: {(await r.text())[:200]}")
                data = await r.json()
            raw = data["choices"][0]["message"]["content"].strip().strip("`")
            if raw.startswith("json"):
                raw = raw[4:].strip()
            out = json.loads(raw)
            return {"approve": bool(out.get("approve")),
                    "confidence": float(out.get("confidence", 0)),
                    "reason": str(out.get("reason", "")), "skipped": False}
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"LLM review failed ({self.provider}): {e} — quant signal stands.")
            return {"approve": True, "confidence": 1.0, "reason": "LLM unavailable, quant signal stands", "skipped": True}

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
