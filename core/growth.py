"""
Growth profile — the $10 -> $1,000 ladder, as code (see STRATEGY_GROWTH.md).

Reality first: 100x in a month needs +23.3% per trading day compounded.
This profile does not promise that. It gives the attempt its best
structure while making the blow-up rules automatic:

  * Phases are defined by equity MULTIPLE of the starting balance, so the
    same ladder works on a cent account (start 1,000 USC) or a standard
    account (start $10), and falling back a phase is automatic — risk is
    always a function of where the account IS, not where it was.
  * Risk per trade: 5% while small, stepping DOWN to 3%, then 2%, then
    1% after the target — the opposite of what blown accounts do.
  * Kill rules: -10% in a day stops the day; max 2-3 trades a day;
    London/New York overlap session only; one symbol (XAUUSD default).
  * After the target (100x) the profile locks to 1% risk permanently.
"""
from dataclasses import dataclass
from datetime import datetime, time, timezone

from config import settings


@dataclass
class Phase:
    name: str
    min_multiple: float
    max_multiple: float
    risk_pct: float
    max_trades_per_day: int


PHASES = [
    Phase("P1 Survival", 1.0, 3.0, 5.0, 2),
    Phase("P2 Momentum", 3.0, 10.0, 5.0, 2),
    Phase("P3 Compounding", 10.0, 35.0, 3.0, 2),
    Phase("P4 Run", 35.0, 100.0, 2.0, 3),
    Phase("TARGET REACHED", 100.0, float("inf"), 1.0, 3),
]


class GrowthLadder:
    def __init__(self, state):
        self.state = state  # BotState

    # --- start balance anchoring ---
    # Explicit GROWTH_START_BALANCE (from .env) always wins: it fixes the
    # watch-out where the ladder auto-anchors to whatever equity it first
    # sees (a top-up, or the $10,000 paper balance) and then locks every
    # phase boundary to that wrong number. 0 keeps the legacy auto-anchor.
    def anchor(self, equity: float) -> float:
        explicit = float(getattr(settings, "GROWTH_START_BALANCE", 0) or 0)
        if explicit > 0:
            stored = float(self.state.data.get("growth_start_balance") or 0)
            if stored != explicit:
                self.state.data["growth_start_balance"] = explicit
                self.state.save()
            return explicit
        start = float(self.state.data.get("growth_start_balance") or 0)
        if start <= 0 and equity > 0:
            start = equity
            self.state.data["growth_start_balance"] = start
            self.state.save()
        return start

    def phase_for(self, equity: float) -> Phase:
        start = self.anchor(equity)
        multiple = (equity / start) if start else 1.0
        for p in PHASES:
            if p.min_multiple <= multiple < p.max_multiple:
                return p
        return PHASES[0]

    def status(self, equity: float) -> dict:
        start = self.anchor(equity)
        p = self.phase_for(equity)
        return {
            "profile": "growth",
            "start_balance": start,
            "start_balance_source": "env" if float(getattr(settings, "GROWTH_START_BALANCE", 0) or 0) > 0 else "auto",
            "equity": equity,
            "multiple": round(equity / start, 2) if start else 1.0,
            "target_multiple": 100.0,
            "phase": p.name,
            "risk_pct": p.risk_pct,
            "max_trades_per_day": p.max_trades_per_day,
            "trades_today": self.trades_today(),
            "daily_loss_limit_pct": float(settings.GROWTH_DAILY_LOSS_PCT),
            "min_ensemble_agreement_pct": float(settings.GROWTH_MIN_AGREEMENT_PCT),
            "symbol": settings.GROWTH_SYMBOL,
        }

    # --- daily trade counter (persisted via BotState) ---
    def trades_today(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        if self.state.data.get("growth_day_key") != today:
            return 0
        return int(self.state.data.get("growth_trades_today") or 0)

    def record_trade_opened(self):
        today = datetime.now(timezone.utc).date().isoformat()
        if self.state.data.get("growth_day_key") != today:
            self.state.data["growth_day_key"] = today
            self.state.data["growth_trades_today"] = 0
        self.state.data["growth_trades_today"] = int(self.state.data.get("growth_trades_today") or 0) + 1
        self.state.save()

    def can_trade(self, equity: float) -> tuple[bool, str]:
        p = self.phase_for(equity)
        if self.trades_today() >= p.max_trades_per_day:
            return False, f"growth cap: {p.max_trades_per_day} trades/day in {p.name}"
        return True, "ok"

    # --- session filter: London / New York overlap only ---
    def in_session(self, now: datetime | None = None) -> bool:
        if not settings.GROWTH_SESSION_FILTER:
            return True
        now = now or datetime.now(timezone.utc)
        sh, sm = (int(x) for x in settings.GROWTH_SESSION_START_UTC.split(":"))
        eh, em = (int(x) for x in settings.GROWTH_SESSION_END_UTC.split(":"))
        t = now.time()
        return time(sh, sm) <= t <= time(eh, em)
