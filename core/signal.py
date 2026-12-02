"""A trade signal, with hard validation. An invalid signal can never trade."""
from dataclasses import dataclass, field


@dataclass
class TradeSignal:
    asset: str
    direction: str  # long | short | neutral
    entry_price: float
    tp: float
    sl: float
    confidence: float  # 0..1
    rationale: str = ""
    score: int = 0     # quant confluence score 0..100
    atr: float = 0.0
    meta: dict = field(default_factory=dict)

    def validate(self, min_rr: float = 1.5) -> list[str]:
        """Returns a list of problems. Empty list = valid."""
        problems = []
        if self.direction not in ("long", "short"):
            problems.append(f"direction {self.direction!r} is not tradable")
            return problems
        if self.entry_price <= 0 or self.tp <= 0 or self.sl <= 0:
            problems.append("entry/tp/sl must all be positive")
            return problems
        if not 0.0 <= self.confidence <= 1.0:
            problems.append("confidence must be between 0 and 1")
        if self.direction == "long":
            if not self.sl < self.entry_price < self.tp:
                problems.append("long needs SL < entry < TP")
        else:
            if not self.tp < self.entry_price < self.sl:
                problems.append("short needs TP < entry < SL")
        if self.risk_reward() < min_rr:
            problems.append(f"risk/reward {self.risk_reward():.2f} below {min_rr}")
        return problems

    def risk_per_unit(self) -> float:
        return abs(self.entry_price - self.sl)

    def risk_reward(self) -> float:
        risk = self.risk_per_unit()
        if risk <= 0:
            return 0.0
        reward = abs(self.tp - self.entry_price)
        return reward / risk


def parse_signal(data: dict | None, min_rr: float = 1.5) -> TradeSignal | None:
    """Parse an LLM / fallback dict into a validated signal, or None."""
    if not data:
        return None
    try:
        sig = TradeSignal(
            asset=str(data["asset"]),
            direction=str(data["direction"]).lower(),
            entry_price=float(data["entry_price"]),
            tp=float(data["tp"]),
            sl=float(data["sl"]),
            confidence=float(data["confidence"]),
            rationale=str(data.get("rationale", "")),
            score=int(data.get("score", 0)),
            atr=float(data.get("atr", 0.0)),
        )
    except (KeyError, TypeError, ValueError):
        return None
    if sig.validate(min_rr):
        return None
    return sig
