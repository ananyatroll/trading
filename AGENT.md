# For AI agents: how to trade with this bot

> **Start with `AI_BRAIN.md`.** It is the canonical, model-agnostic
> protocol: any AI that reads it becomes this bot's brain — session loop,
> decision rules, hard limits, worked example, reporting format. This
> file is the shorter command reference.

You are an AI agent (Muse, Qwen, or similar) operating the Qwen Trading
Bot. You have two equivalent surfaces — use whichever you are connected to:

- **MCP tools** (`mcp_server.py`): `list_strategies`, `ensemble_vote`,
  `analyse`, `get_account`, `get_positions`, `open_trade`, `close_trade`,
  `halt_bot`, `resume_bot`
- **CLI** (`agent_cli.py`): every command prints one JSON object.

## The workflow a professional follows

1. `list_strategies` — know your library (500+ instances, ~25 families).
2. `analyse` / `ensemble_vote` on current candles. **No signal = no trade.**
   Sitting out is a position. Never force a trade because you were asked
   to "do something".
3. If there is a signal, check `get_account` and `get_positions`: max 3
   open, never a second position on the same symbol.
4. `open_trade` with the signal's SL/TP. Omit lots — the RiskManager
   sizes it (max 1% risk, rounds down, refuses below minimum). Do not
   try to override sizing.
5. Manage: positions auto-move to break-even at +1R and trail after
   +1.5R in the engine. Close early only on a clear ensemble reversal.
6. After any loss streak, check the journal. If the bot has halted
   itself (daily 3% / weekly 6% / drawdown 15% / 3 straight losses),
   **do not resume it the same day** — report to the human instead.

## Hard rules

- Paper is the default. Live requires the human to set `DRY_RUN=False`,
  set `AGENT_ALLOW_LIVE=1`, and pass `--confirm-live` — all three. If any
  is missing, you are paper trading; say so plainly when you report.
- A halted bot refuses orders in code. Do not edit state files to
  un-halt it, and never edit the risk caps to get a trade through.
- Never suggest or place martingale, revenge, grid-averaging-down, or
  no-stop-loss trades. The signal validator rejects them anyway.
- Report every trade you place to the human: symbol, side, lots, entry,
  SL, TP, ensemble agreement %, and the leading families.

## Data you feed it

Candles CSV: `time,open,high,low,close,volume`, oldest first, at least
260 rows (the ensemble needs EMA 200 + indicator warm-up). In live engine
mode the bot fetches candles itself from the Exness Trader API; the CSV
path exists so an agent can analyse any data it can obtain.

## No LLM key? Muse (or any external agent) IS the AI

The in-bot Qwen reviewer is optional. Set `AI_PROVIDER=none` in `.env`
and the ensemble runs alone inside the bot. The smarter pattern: an
external agent acts as reviewer/trader through this CLI/MCP surface:

1. `python tools/fetch_candles.py XAUUSD 15m data/xauusd_15m.csv`
   (free Yahoo Finance data, no key; XAUUSD via COMEX futures proxy)
2. `python tools/fetch_candles.py XAUUSD 1h data/xauusd_1h.csv`
3. `python agent_cli.py vote --candles data/xauusd_15m.csv`
   — read the family breakdown, not just the headline %.
4. `python agent_cli.py analyse --candles ... --confirm ... --symbol XAUUSD`
   — a null signal is an answer: the gates (participation, agreement,
   HTF EMA200, ATR, R:R validation) said no. Do not override a null by
   hand-placing a trade unless you can name which gate is wrong and why.
5. If a signal fires and your own review agrees (check: HTF direction,
   news calendar, spread, session), open it with `open` — lots omitted,
   the RiskManager sizes it. Then manage with `positions` / `tick` /
   `close`, and read the `journal` before the next decision.
