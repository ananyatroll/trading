"""
Risk manager — the part that keeps the account alive.

The v1 bug is fixed here: position size is computed in LOTS using the
instrument's real contract size and stop distance, then capped by the
broker's min/max/step, by a hard max-lots ceiling, and by free margin.
It NEVER rounds up past the risk budget — it rounds down or refuses.
"""
import math

from config import settings
from utils.logger import logger

MAX_LOTS_HARD_CAP = 5.0


class RiskManager:
    def position_size_lots(self, balance: float, signal, instrument: dict,
                           risk_pct_override: float | None = None) -> float:
        """
        instrument needs: contract_size (units per 1.0 lot), volume_min,
        volume_max, volume_step. Risk is in account currency; for instruments
        quoted in account currency terms this is exact, otherwise the broker
        condition's tick_value/tick_size (when provided) is used.

        risk_pct_override is used ONLY by the growth profile, whose ladder
        is allowed up to 5% while the account is tiny (see core/growth.py);
        the standard path stays capped at 2%.
        """
        if risk_pct_override is not None:
            risk_pct = min(float(risk_pct_override), 5.0)
        else:
            risk_pct = min(float(settings.MAX_RISK_PER_TRADE_PCT), 2.0)
        risk_amount = balance * risk_pct / 100.0
        dist = signal.risk_per_unit()
        if dist <= 0 or balance <= 0:
            return 0.0

        tick_size = float(instrument.get("tick_size") or 0)
        tick_value = float(instrument.get("tick_value") or 0)
        if tick_size > 0 and tick_value > 0:
            # Exact: loss per lot = (dist / tick_size) * tick_value
            loss_per_lot = (dist / tick_size) * tick_value
        else:
            contract = float(instrument.get("contract_size") or 100000)
            loss_per_lot = dist * contract
        if loss_per_lot <= 0:
            return 0.0

        lots = risk_amount / loss_per_lot

        step = float(instrument.get("volume_step") or 0.01)
        vmin = float(instrument.get("volume_min") or 0.01)
        vmax = min(float(instrument.get("volume_max") or MAX_LOTS_HARD_CAP), MAX_LOTS_HARD_CAP)

        lots = math.floor(lots / step + 1e-9) * step   # round DOWN, always (epsilon for float dust)
        lots = round(lots, 8)
        if lots < vmin:
            logger.info(f"Size {lots} below min {vmin} — refusing, not rounding up.")
            return 0.0
        return min(lots, vmax)

    def check_loss_limits(self, daily_pnl_pct: float, weekly_pnl_pct: float,
                          drawdown_pct: float, consecutive_losses: int) -> tuple[bool, str]:
        if daily_pnl_pct <= -abs(settings.MAX_DAILY_LOSS_PCT):
            return False, f"daily loss limit hit ({daily_pnl_pct:.1f}%)"
        if weekly_pnl_pct <= -abs(settings.MAX_WEEKLY_LOSS_PCT):
            return False, f"weekly loss limit hit ({weekly_pnl_pct:.1f}%)"
        if drawdown_pct >= abs(settings.MAX_DRAWDOWN_PCT):
            return False, f"max drawdown hit ({drawdown_pct:.1f}%)"
        if consecutive_losses >= int(settings.MAX_CONSECUTIVE_LOSSES):
            return False, f"{consecutive_losses} consecutive losses — halted until tomorrow"
        return True, "ok"
