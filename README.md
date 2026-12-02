# Qwen Trading Bot v2 — Professional Edition

An autonomous trading bot for **Exness**, rebuilt from the v1 MT5 bot.

**What changed in v2**

| Area | v1 (MT5 bot) | v2 (this) |
|---|---|---|
| Broker | MetaTrader 5 desktop terminal (Windows only) | **Exness Trader API — the website / Web Terminal API** (`api.exness.com`, REST + WebSocket). No MT5, runs on any server |
| Brain | LLM (DeepSeek) invented every trade | **Quant confluence strategy** (HTF trend + pullback + momentum + ADX) scores every setup 0–100. **Qwen only reviews** a finished signal and can veto it |
| Position size | Units confused with lots, rounded **up** to minimum — could risk far more than 1% | Real lot sizing from the instrument's contract size / tick value, rounded **down**, hard-capped, refused if below minimum |
| Positions | Kept in RAM, never synced, never managed | Read from the broker every cycle; **break-even at +1R, ATR trailing after +1.5R** |
| Safety | Daily/weekly/monthly limits in RAM only | Persisted halts: daily 3%, weekly 6%, drawdown 15%, 3 consecutive losses, per-symbol cooldown after a loss, one position per symbol, max 3 open |
| Records | Nothing | Every signal, review, order and halt journaled to `state/trade_journal.jsonl` |
| Testing | Empty test files, junk `patch*.py` files in the repo | Real test suite + a backtester |

Default mode is **paper trading**. Nothing real is risked until you flip one switch, on purpose.

## The 500+ strategy ensemble

The bot does not follow one strategy. `core/strategies.py` builds a
library of **560 strategy instances**: 24 well-known families (EMA/MACD
trend, Donchian/Keltner/range breakouts, RSI/CCI/Stochastic/Williams %R
momentum and mean-reversion, Bollinger both ways, Supertrend, ADX,
Ichimoku, VWAP, Heikin Ashi, ATR expansion…) × their parameter grids ×
4 confirmation filters (none, ADX≥20, RSI zone, EMA-200 trend).
Every instance votes long/short/flat on every scan. A trade needs:

- at least 80 strategies actually voting (not flat),
- at least 58% of votes on one side,
- the H1 EMA-200 trend agreeing,
- then Qwen's review, the spread check, and the risk manager.

That is the professional version of "use the best strategies": no single
strategy is trusted, the crowd of them is — and the breakdown of every
vote is journaled, so you can see exactly which families led a trade.

## Let an AI agent trade on it

The bot ships an agent surface. **`AI_BRAIN.md` is the brain protocol —
any AI that reads it can operate this bot as its judgment layer, no
built-in LLM key needed** (see `AGENT.md` for the command reference):

- **MCP server** — `python mcp_server.py` exposes `list_strategies`,
  `ensemble_vote`, `analyse`, `get_account`, `get_positions`,
  `open_trade`, `close_trade`, `halt_bot`, `resume_bot` as native tools
  for Muse and other MCP clients.
- **Agent CLI** — `python agent_cli.py strategies|analyse|vote|account|positions|open|tick|close|halt|resume|journal`,
  one JSON object per command, persistent paper account.

Agent safety is in code, not in promises: paper by default; live needs
`DRY_RUN=False` **and** `AGENT_ALLOW_LIVE=1` **and** `--confirm-live`;
a halted bot refuses agent orders; position size comes from the
RiskManager, never from the agent's request.

## How trading works

1. Every scan, the engine reads account + open positions **from Exness** (never from memory).
2. For each symbol it pulls M15 + H1 candles and runs the strategy:
   trade only with the H1 trend, enter on an M15 pullback to EMA 20 when momentum turns back, require ADX ≥ 20, score ≥ 72/100.
3. SL/TP are ATR-based (SL 1.6×ATR, TP 2.9×ATR ≈ 1.8 R:R).
4. Qwen reviews the signal (`qwen-plus` via DashScope). It can veto or let it stand. If Qwen is down, the quant signal stands — the bot never depends on an LLM.
5. The risk manager sizes the trade in lots (max 1% risk), checks spread, halts and cooldowns, then the order goes to the Exness API with an **idempotency key** (a retry can never double-open) and prices formatted to the instrument's exact digits.
6. Open positions are managed every cycle: break-even, then trailing.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # fill it in
python -m pytest tests/ -q
python main.py
```

### Get your Exness API key (website, not MT5)

1. Log in to your **Exness Personal Area** on the website.
2. Open **API Management** and generate an API key for your trading account.
3. Copy the **API key**, the **private seed**, and your **account ID** into `.env` (`EXNESS_API_KEY`, `EXNESS_PRIVATE_KEY_SEED`, `EXNESS_ACCOUNT_ID`).
4. Notes from Exness's API terms: you are responsible for every order your key sends; delete stale keys in the Personal Area; report a leaked key to Exness immediately. Availability is eligibility/region dependent — if your Personal Area has no API section, your account type/region does not have it yet.

> Endpoint paths are centralised in `ENDPOINTS` at the top of `brokers/exness_web.py`. Exness versions its API — if a call returns 404, compare that one dict against the OpenAPI spec linked from your Personal Area API page. Run a read-only check first: connect the broker and call `verify_connection()` — it tours account, limits and instruments and prints exactly what the server says, sending no orders.

### Get your Qwen key

Alibaba Cloud **Model Studio (DashScope)** → API keys → put it in `.env` as `QWEN_API_KEY`. Or set `AI_PROVIDER=deepseek`, or `AI_PROVIDER=none` to trade on quant signals only.

### Telegram

Create a bot with BotFather, put the token and **your chat ID** in `.env`.
Commands: `/start /stop /status /positions /balance /halt /resume`.

## Going live — read this first

1. Run paper (`DRY_RUN=True`) for at least 2–4 weeks. Read the journal.
2. Backtest your symbols: `python backtest.py candles_EURUSD.csv EURUSD`
   (CSV: `time,open,high,low,close,volume`).
3. Start live on the smallest account size you can, with the default risk settings. Never raise `MAX_RISK_PER_TRADE_PCT` above 2.
4. This bot can lose money. Automation does not remove market risk — it only enforces discipline. The halts are there so a bad week cannot become a blown account.

## Layout

```
config.py               all settings, from .env
core/strategy.py        confluence strategy (the brain)
core/risk_manager.py    lot sizing + loss limits
core/engine.py          scan loop + position management
core/state.py           persisted halts / cooldowns / equity trackers
core/signal.py          signal type + hard validation
brokers/exness_web.py   Exness Trader API client (signed REST, idempotent orders)
brokers/paper.py        paper broker (spread, slippage, SL/TP, BE, trailing)
brokers/base.py         broker interface — paper and live are interchangeable
ai/llm_client.py        Qwen (default) / DeepSeek reviewer
interfaces/telegram_bot.py
backtest.py             strategy backtester
tests/test_bot.py       unit tests
```
