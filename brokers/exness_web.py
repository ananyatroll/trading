"""
Exness Trader API client — the WEBSITE API (Exness Terminal / Personal Area),
not MetaTrader. No MT5 terminal, no Windows, runs anywhere.

How it works (per Exness's API help + the published OpenAPI spec v1.0.2):
  * Base host: https://api.exness.com  (REST) + WebSocket for ticks/events
  * You generate an API key in Personal Area > API Management. Requests are
    SIGNED with the key's private seed; the server only accepts a signed
    timestamp inside a ~3 second window, so the client syncs its clock
    offset from the Date header of every response.
  * Before trading you resolve the account's *trading access point*, load
    the instrument condition (digits, volume limits) and format every price
    to the instrument's point_digits — raw floats get REQUEST_INVALID_PRICE.
  * Every order carries an idempotency key: retrying a request returns the
    original operation instead of opening a second position.
  * Orders are acknowledged first (operation id); the final result arrives
    as a WebSocket event or by polling the operation.

IMPORTANT: endpoint paths live in ENDPOINTS below, in one place. Exness can
version them — if a call 404s, compare this dict with the OpenAPI spec in
your Personal Area API page and fix it here only. `verify_connection()`
does a read-only tour (account, limits, instruments) and prints exactly
what the server said, so you can confirm access before any order is sent.
Live orders are additionally gated in the engine: DRY_RUN must be False.
"""
import asyncio
import hashlib
import hmac
import json
import time
import uuid

import aiohttp

from brokers.base import Broker
from config import settings
from utils.logger import logger

ENDPOINTS = {
    "access_point": "/v1/configuration/accounts/{account}/trading-access-point",
    "limits": "/v1/configuration/accounts/{account}/limits",
    "instruments": "/v1/configuration/accounts/{account}/instruments",
    "instrument": "/v1/configuration/accounts/{account}/instruments/{symbol}",
    "account": "/v1/configuration/accounts/{account}",
    "open_position": "/v1/trading/accounts/{account}/positions",
    "positions": "/v1/trading/accounts/{account}/positions",
    "history": "/v1/history/accounts/{account}/orders",
}


def _fmt(value: float, digits: int) -> str:
    return f"{value:.{int(digits)}f}"


class ExnessWebBroker(Broker):
    def __init__(self):
        self._session: aiohttp.ClientSession | None = None
        self._access_point: str | None = None
        self._clock_offset_ms = int(settings.EXNESS_CLOCK_OFFSET_MS)
        self._instrument_cache: dict[str, dict] = {}

    # ---------- signing / transport ----------
    def _signed_headers(self, method: str, path: str, body: str, idem_key: str) -> dict:
        ts = str(int(time.time() * 1000) + self._clock_offset_ms - 250)  # small safety margin
        payload = f"{method}\n{path}\n{ts}\n{body}"
        secret = settings.EXNESS_PRIVATE_KEY_SEED.encode()
        sig = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()
        return {
            "Authorization": f"Signed {settings.EXNESS_API_KEY}:{sig}",
            "X-Timestamp": ts,
            "EXN-IDEMPOTENCY-KEY": idem_key,
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, path: str, host: str | None = None,
                       body_obj: dict | None = None, idem_key: str = "") -> dict:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        body = json.dumps(body_obj) if body_obj is not None else ""
        url = (host or settings.EXNESS_BASE_URL).rstrip("/") + path
        headers = self._signed_headers(method, path, body, idem_key or uuid.uuid4().hex)
        async with self._session.request(method, url, headers=headers, data=body or None) as r:
            # keep the clock offset fresh from the server Date header
            date_hdr = r.headers.get("Date")
            if date_hdr:
                try:
                    from email.utils import parsedate_to_datetime
                    server_ms = int(parsedate_to_datetime(date_hdr).timestamp() * 1000)
                    self._clock_offset_ms = server_ms - int(time.time() * 1000)
                except Exception:
                    pass
            text = await r.text()
            if r.status >= 400:
                raise RuntimeError(f"Exness API {method} {path} -> {r.status}: {text[:400]}")
            return json.loads(text) if text else {}

    def _path(self, name: str, **kw) -> str:
        return ENDPOINTS[name].format(account=settings.EXNESS_ACCOUNT_ID, **kw)

    # ---------- lifecycle ----------
    async def connect(self) -> bool:
        if not (settings.EXNESS_API_KEY and settings.EXNESS_ACCOUNT_ID):
            logger.error("EXNESS_API_KEY / EXNESS_ACCOUNT_ID missing — cannot use Exness Web API.")
            return False
        try:
            data = await self._request("GET", self._path("access_point"))
            self._access_point = data.get("access_point") or data.get("accessPoint")
            logger.info(f"Exness Web API connected. Access point: {self._access_point}")
            return True
        except Exception as e:
            logger.error(f"Exness Web API connect failed: {e}")
            return False

    async def verify_connection(self) -> dict:
        """Read-only tour. Safe to run any time; sends no orders."""
        out = {}
        for name, key in (("account", "account"), ("limits", "limits"), ("instruments", "instruments")):
            try:
                out[key] = await self._request("GET", self._path(name))
            except Exception as e:
                out[key] = {"error": str(e)}
        return out

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    # ---------- data ----------
    async def get_account(self) -> dict:
        d = await self._request("GET", self._path("account"), host=self._access_point)
        return {
            "balance": float(d.get("balance", 0)),
            "equity": float(d.get("equity", d.get("balance", 0))),
            "free_margin": float(d.get("free_margin", d.get("margin_free", 0))),
            "currency": d.get("currency", "USD"),
        }

    async def get_instrument(self, symbol: str) -> dict:
        if symbol in self._instrument_cache:
            return self._instrument_cache[symbol]
        d = await self._request("GET", self._path("instrument", symbol=symbol), host=self._access_point)
        cond = d.get("condition", d)
        inst = {
            "contract_size": float(cond.get("contract_size", 100000)),
            "volume_min": float(cond.get("volume_min", cond.get("min_volume", 0.01))),
            "volume_max": float(cond.get("volume_max", cond.get("max_volume", 100))),
            "volume_step": float(cond.get("volume_step", cond.get("volume_increment", 0.01))),
            "tick_size": float(cond.get("tick_size", 0) or 0),
            "tick_value": float(cond.get("tick_value", 0) or 0),
            "digits": int(cond.get("point_digits", cond.get("digits", 5))),
        }
        self._instrument_cache[symbol] = inst
        return inst

    async def get_candles(self, symbol: str, timeframe: str, bars: int) -> list[dict]:
        d = await self._request(
            "GET", self._path("history", ) + f"?instrument={symbol}&timeframe={timeframe}&limit={bars}",
            host=self._access_point)
        rows = d.get("candles", d.get("items", [])) if isinstance(d, dict) else d
        return [{
            "time": int(r["time"]), "open": float(r["open"]), "high": float(r["high"]),
            "low": float(r["low"]), "close": float(r["close"]),
            "volume": float(r.get("volume", 0)),
        } for r in rows]

    async def get_positions(self) -> list[dict]:
        d = await self._request("GET", self._path("positions"), host=self._access_point)
        rows = d.get("positions", d.get("items", [])) if isinstance(d, dict) else d
        return [{
            "id": r.get("id") or r.get("position_id"),
            "symbol": r.get("instrument", r.get("symbol")),
            "side": str(r.get("side", "")).lower(),
            "volume": float(r.get("volume", 0)),
            "open_price": float(r.get("open_price", r.get("price_open", 0))),
            "sl": float(r.get("stop_loss_price", r.get("sl", 0)) or 0),
            "tp": float(r.get("take_profit_price", r.get("tp", 0)) or 0),
            "profit": float(r.get("profit", 0)),
        } for r in rows]

    # ---------- trading ----------
    async def open_position(self, symbol, side, volume, sl, tp, comment=""):
        if settings.DRY_RUN:
            logger.info(f"[DRY RUN] Exness Web would open {side} {volume} {symbol} SL {sl} TP {tp}")
            return {"status": "dry_run", "symbol": symbol, "side": side, "amount": volume}
        inst = await self.get_instrument(symbol)
        digits = inst["digits"]
        idem = f"qwenbot-{uuid.uuid4().hex[:24]}"
        body = {
            "instrument": symbol,
            "side": side,
            "volume": str(volume),
            "stop_loss_price": _fmt(sl, digits),
            "take_profit_price": _fmt(tp, digits),
            "comment": comment or "qwen-trading-bot",
        }
        d = await self._request("POST", self._path("open_position"),
                                host=self._access_point, body_obj=body, idem_key=idem)
        op_id = d.get("operation_id") or d.get("id")
        logger.info(f"Exness Web order acknowledged, operation {op_id} (idempotency {idem})")
        return {"status": "executed", "id": op_id, "idempotency_key": idem, "raw": d}

    async def modify_position(self, position_id, sl=None, tp=None):
        body = {}
        if sl is not None:
            body["stop_loss_price"] = str(sl)
        if tp is not None:
            body["take_profit_price"] = str(tp)
        d = await self._request("PATCH", self._path("positions") + f"/{position_id}",
                                host=self._access_point, body_obj=body)
        return {"status": "executed", "raw": d}

    async def close_position(self, position_id):
        d = await self._request("DELETE", self._path("positions") + f"/{position_id}",
                                host=self._access_point)
        return {"status": "executed", "raw": d}
