# For AI agents: how to trade with this bot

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
