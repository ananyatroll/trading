"""
Agent CLI — the trading surface for an AI agent (Muse, Qwen, any LLM).

Every command prints ONE JSON object and nothing else, so an agent can
parse it reliably. Paper account is persistent (state/paper_account.json),
so analyse -> trade -> manage works across separate calls.

Safety model (do not bypass):
  * Default is PAPER. Live trading needs ALL of: DRY_RUN=False in .env,
    AGENT_ALLOW_LIVE=1 in the environment, and --confirm-live on the call.
  * Halts in state/bot_state.json are respected: a halted bot refuses.
  * Position size is computed by the RiskManager when --lots is omitted;
    an agent cannot talk the CLI into oversizing — the caps are in code.

Commands:
  strategies                       count + families of the 500+ library
  analyse --candles f.csv --symbol EURUSD [--confirm f2.csv]
  vote    --candles f.csv          full ensemble vote breakdown
  account                          paper account (or live, if enabled)
  positions
  open    --symbol EURUSD --side buy --sl 1.09 --tp 1.13 [--lots 0.1] --price 1.10
  tick    --symbol EURUSD --price 1.115   advance paper market, fires SL/TP
  close   --id 3
  halt | resume | journal [--n 20]
CSV format: time,open,high,low,close,volume
"""
import argparse
import asyncio
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brokers.paper import PaperBroker
from config import settings
from core.ensemble import Ensemble
from core.risk_manager import RiskManager
from core.signal import TradeSignal
from core.state import BotState
from core.strategies import REGISTRY, FAMILIES

PAPER_FILE = os.environ.get("PAPER_ACCOUNT_FILE", "state/paper_account.json")


def out(obj):
    print(json.dumps(obj, indent=2, default=str))


def load_candles(path):
    def _t(v):
        v = str(v).strip()
        try:
            return int(float(v))
        except ValueError:  # ISO 8601, e.g. 2026-11-27T14:30:00Z
            from datetime import datetime, timezone
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())

    with open(path) as f:
        return [{"time": _t(r["time"]), "open": float(r["open"]), "high": float(r["high"]),
                 "low": float(r["low"]), "close": float(r["close"]),
                 "volume": float(r.get("volume", 0))} for r in csv.DictReader(f)]


def paper():
    return PaperBroker.load(PAPER_FILE)


def live_allowed(args) -> bool:
    return (not settings.DRY_RUN and os.environ.get("AGENT_ALLOW_LIVE") == "1"
            and getattr(args, "confirm_live", False))


async def amain(args) -> dict:
    cmd = args.command
    if cmd == "strategies":
        return {"strategies_total": len(REGISTRY), "families": len(FAMILIES),
                "family_names": sorted(FAMILIES.keys()),
                "note": "family x parameter grid x confirmation filter = one strategy instance"}

    if cmd in ("analyse", "vote"):
        candles = load_candles(args.candles)
        confirm = load_candles(args.confirm) if args.confirm else candles
        ens = Ensemble()
        if cmd == "vote":
            return ens.vote_breakdown(candles)
        sig = ens.analyse(args.symbol, candles, confirm, candles[-1]["close"])
        if not sig:
            return {"signal": None, "reason": "ensemble standards not met (agreement/participation/HTF/ATR)"}
        return {"signal": sig.__dict__}

    if cmd == "session":
        # One-call situational awareness for any AI brain (see AI_BRAIN.md §2.1)
        from core.growth import GrowthLadder
        broker = paper()
        acc = await broker.get_account()
        state = BotState()
        return {
            "mode": "live" if not settings.DRY_RUN else "paper",
            "profile": settings.ACCOUNT_PROFILE,
            "halted": bool(state.data["halted"]),
            "halt_reason": state.data.get("halt_reason"),
            "account": acc,
            "positions": await broker.get_positions(),
            "growth": (GrowthLadder(state).status(acc["equity"])
                       if settings.ACCOUNT_PROFILE == "growth" else None),
            "consecutive_losses": state.data.get("consecutive_losses", 0),
        }

    if cmd == "growth":
        from core.growth import GrowthLadder
        broker = paper()
        acc = await broker.get_account()
        equity = args.equity if args.equity is not None else acc["equity"]
        return {"mode": "paper", **GrowthLadder(BotState()).status(equity)}

    if cmd == "halt":
        BotState().halt("halted via agent CLI")
        return {"halted": True}
    if cmd == "resume":
        BotState().resume()
        return {"halted": False}
    if cmd == "journal":
        path = settings.JOURNAL_FILE
        rows = []
        if os.path.exists(path):
            with open(path) as f:
                rows = [json.loads(x) for x in f.readlines()[-args.n:]]
        return {"journal": rows}

    # --- account / trading commands: paper unless fully gated live ---
    if live_allowed(args):
        from brokers.exness_web import ExnessWebBroker
        broker = ExnessWebBroker()
        await broker.connect()
        mode = "live"
    else:
        broker = paper()
        mode = "paper"

    if cmd == "account":
        return {"mode": mode, "account": await broker.get_account()}
    if cmd == "positions":
        return {"mode": mode, "positions": await broker.get_positions()}

    if cmd == "open":
        state = BotState()
        if state.data["halted"]:
            return {"status": "refused", "reason": f"bot is halted: {state.data['halt_reason']}"}
        side = args.side.lower()
        direction = "long" if side == "buy" else "short"
        sig = TradeSignal(args.symbol, direction, args.price, tp=args.tp, sl=args.sl,
                          confidence=1.0, rationale="agent CLI order")
        problems = sig.validate(settings.MIN_RISK_REWARD_RATIO)
        if problems:
            return {"status": "refused", "reason": problems}
        if mode == "paper":
            broker.set_candles(args.symbol, [{"time": 0, "open": args.price, "high": args.price,
                                              "low": args.price, "close": args.price, "volume": 0}])
        inst = await broker.get_instrument(args.symbol)
        acc = await broker.get_account()
        lots = args.lots or RiskManager().position_size_lots(acc["balance"], sig, inst)
        if lots <= 0:
            return {"status": "refused", "reason": "risk manager sized the trade at 0 lots"}
        res = await broker.open_position(args.symbol, side, lots, args.sl, args.tp,
                                         comment="agent-cli")
        if mode == "paper":
            broker.save(PAPER_FILE)
        return {"mode": mode, "lots": lots, "order": res}

    if cmd == "tick":
        if mode != "paper":
            return {"status": "refused", "reason": "tick only exists in paper mode"}
        closed = broker.on_tick(args.symbol, args.price)
        broker.save(PAPER_FILE)
        return {"mode": mode, "closed_trades": closed,
                "account": await broker.get_account()}

    if cmd == "close":
        res = await broker.close_position(args.id)
        if mode == "paper":
            broker.save(PAPER_FILE)
        return {"mode": mode, "result": res}

    return {"error": f"unknown command {cmd}"}


def main():
    ap = argparse.ArgumentParser(description="AI-agent trading CLI (JSON in/out)")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("strategies")
    for name in ("analyse", "vote"):
        p = sub.add_parser(name)
        p.add_argument("--candles", required=True)
        p.add_argument("--confirm")
        p.add_argument("--symbol", default="EURUSD")
    sub.add_parser("session")
    p = sub.add_parser("growth")
    p.add_argument("--equity", type=float)
    sub.add_parser("account")
    sub.add_parser("positions")
    p = sub.add_parser("open")
    p.add_argument("--symbol", required=True)
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--price", required=True, type=float)
    p.add_argument("--sl", required=True, type=float)
    p.add_argument("--tp", required=True, type=float)
    p.add_argument("--lots", type=float)
    p.add_argument("--confirm-live", action="store_true")
    p = sub.add_parser("tick")
    p.add_argument("--symbol", required=True)
    p.add_argument("--price", required=True, type=float)
    p = sub.add_parser("close")
    p.add_argument("--id", required=True, type=int)
    p.add_argument("--confirm-live", action="store_true")
    sub.add_parser("halt")
    sub.add_parser("resume")
    p = sub.add_parser("journal")
    p.add_argument("--n", type=int, default=20)
    args = ap.parse_args()
    out(asyncio.run(amain(args)))


if __name__ == "__main__":
    main()
