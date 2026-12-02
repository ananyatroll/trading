"""Persistent state + trade journal. Survives restarts — v1 kept it in RAM."""
import json
import os
from datetime import date, datetime, timezone

from config import settings


def _ensure_parent(path: str):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)


class BotState:
    def __init__(self):
        self.data = {
            "halted": False,
            "halt_reason": "",
            "peak_equity": 0.0,
            "day_key": "",
            "day_start_equity": 0.0,
            "week_key": "",
            "week_start_equity": 0.0,
            "consecutive_losses": 0,
            "cooldowns": {},  # symbol -> unix ts until which it is benched
        }
        self.load()

    def load(self):
        try:
            with open(settings.STATE_FILE) as f:
                self.data.update(json.load(f))
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    def save(self):
        _ensure_parent(settings.STATE_FILE)
        tmp = settings.STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, settings.STATE_FILE)

    # --- equity trackers ---
    def roll_periods(self, equity: float):
        today = date.today()
        day_key = today.isoformat()
        iso = today.isocalendar()
        week_key = f"{iso.year}-W{iso.week}"
        if self.data["day_key"] != day_key:
            self.data["day_key"] = day_key
            self.data["day_start_equity"] = equity
            self.data["consecutive_losses"] = 0
            if self.data.get("halt_reason", "").startswith("consecutive"):
                self.data["halted"] = False
                self.data["halt_reason"] = ""
        if self.data["week_key"] != week_key:
            self.data["week_key"] = week_key
            self.data["week_start_equity"] = equity
        self.data["peak_equity"] = max(self.data["peak_equity"], equity)
        self.save()

    def daily_pnl_pct(self, equity: float) -> float:
        start = self.data["day_start_equity"]
        return ((equity - start) / start * 100) if start else 0.0

    def weekly_pnl_pct(self, equity: float) -> float:
        start = self.data["week_start_equity"]
        return ((equity - start) / start * 100) if start else 0.0

    def drawdown_pct(self, equity: float) -> float:
        peak = self.data["peak_equity"]
        return ((peak - equity) / peak * 100) if peak else 0.0

    # --- cooldowns ---
    def bench(self, symbol: str, minutes: int):
        self.data["cooldowns"][symbol] = datetime.now(timezone.utc).timestamp() + minutes * 60
        self.save()

    def is_benched(self, symbol: str) -> bool:
        until = self.data["cooldowns"].get(symbol, 0)
        return datetime.now(timezone.utc).timestamp() < until

    def record_result(self, symbol: str, pnl: float):
        if pnl < 0:
            self.data["consecutive_losses"] += 1
            self.bench(symbol, int(settings.COOLDOWN_AFTER_LOSS_MIN))
        elif pnl > 0:
            self.data["consecutive_losses"] = 0
        self.save()

    def halt(self, reason: str):
        self.data["halted"] = True
        self.data["halt_reason"] = reason
        self.save()

    def resume(self):
        self.data["halted"] = False
        self.data["halt_reason"] = ""
        self.save()


def journal(event: dict):
    _ensure_parent(settings.JOURNAL_FILE)
    event = {"ts": datetime.now(timezone.utc).isoformat(), **event}
    with open(settings.JOURNAL_FILE, "a") as f:
        f.write(json.dumps(event) + "\n")
