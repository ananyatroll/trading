"""
Ensemble — the 500+ strategies vote, the majority (with standards) trades.

Rules:
  * Every registry instance votes +1 / -1 / 0 on the primary timeframe.
  * Participation: at least ENSEMBLE_MIN_PARTICIPATION instances must vote
    (a flat, indicator-starved market produces few votes — no trade).
  * Agreement: the winning side must hold at least
    ENSEMBLE_MIN_AGREEMENT_PCT of the votes cast.
  * The higher timeframe must not oppose the direction (EMA 200 gate).
  * SL/TP are ATR-based, exactly like the confluence strategy.
The result is one TradeSignal plus a full breakdown an agent (or you)
can read: how many voted each way, and which families led.
"""
from collections import Counter, defaultdict

from config import settings
from core.signal import TradeSignal
from core.strategies import REGISTRY, Ctx
from utils import indicators as ind


class Ensemble:
    def __init__(self, registry=None):
        self.registry = registry if registry is not None else REGISTRY

    def vote_breakdown(self, candles: list[dict]) -> dict:
        ctx = Ctx(candles)
        votes = Counter()
        per_family = defaultdict(Counter)
        for s in self.registry:
            v = s.vote(ctx)
            votes[v] += 1
            per_family[s.family][v] += 1
        cast = votes[1] + votes[-1]
        return {
            "strategies_total": len(self.registry),
            "votes_long": votes[1],
            "votes_short": votes[-1],
            "votes_flat": votes[0],
            "votes_cast": cast,
            "agreement_pct": (max(votes[1], votes[-1]) / cast * 100) if cast else 0.0,
            "direction": "long" if votes[1] > votes[-1] else ("short" if votes[-1] > votes[1] else "neutral"),
            "families": {fam: {"long": c[1], "short": c[-1], "flat": c[0]}
                         for fam, c in sorted(per_family.items())},
        }

    def analyse(self, symbol: str, primary: list[dict], confirm: list[dict],
                last_price: float) -> TradeSignal | None:
        if len(primary) < 210 or len(confirm) < 210:
            return None
        b = self.vote_breakdown(primary)
        if b["votes_cast"] < int(settings.ENSEMBLE_MIN_PARTICIPATION):
            return None
        threshold = (float(settings.GROWTH_MIN_AGREEMENT_PCT)
                     if settings.ACCOUNT_PROFILE == "growth"
                     else float(settings.ENSEMBLE_MIN_AGREEMENT_PCT))
        if b["agreement_pct"] < threshold:
            return None
        direction = b["direction"]
        if direction == "neutral":
            return None

        # Higher-timeframe gate: never trade against EMA200 on the confirm TF.
        c_close = [c["close"] for c in confirm]
        e200 = ind.ema(c_close, 200)
        if e200 is None:
            return None
        htf = "long" if c_close[-1] > e200 else "short"
        if htf != direction:
            return None

        atr_v = ind.atr(primary, 14)
        if not atr_v or atr_v <= 0:
            return None
        sl_dist = settings.ATR_SL_MULTIPLIER * atr_v
        tp_dist = settings.ATR_TP_MULTIPLIER * atr_v
        if direction == "long":
            sl, tp = last_price - sl_dist, last_price + tp_dist
        else:
            sl, tp = last_price + sl_dist, last_price - tp_dist

        top = sorted(b["families"].items(),
                     key=lambda kv: kv[1]["long" if direction == "long" else "short"], reverse=True)[:3]
        rationale = (f"Ensemble {b['agreement_pct']:.0f}% {direction} "
                     f"({b['votes_long']} long / {b['votes_short']} short of {b['strategies_total']} strategies); "
                     f"led by {', '.join(f[0] for f in top)}; HTF agrees")
        sig = TradeSignal(
            asset=symbol, direction=direction, entry_price=last_price,
            tp=round(tp, 5), sl=round(sl, 5),
            confidence=round(b["agreement_pct"] / 100, 2),
            rationale=rationale, score=int(b["agreement_pct"]), atr=atr_v,
            meta={"ensemble": {k: b[k] for k in ("votes_long", "votes_short", "votes_flat",
                                                  "agreement_pct", "strategies_total")}})
        return sig if not sig.validate(settings.MIN_RISK_REWARD_RATIO) else None
