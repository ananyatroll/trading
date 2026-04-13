from config import settings
from utils.logger import logger

class RiskManager:
    def _safe_float(self, value):
        try:
            if value is None:
                return None
            return float(value)
        except (TypeError, ValueError):
            return None

    def calculate_position_size(self, balance: float, entry_price: float, sl_price: float) -> float:
        # Keep per-trade risk inside the 1-2% capital-preservation framework.
        risk_pct = max(1.0, min(2.0, float(settings.MAX_RISK_PER_TRADE_PCT)))
        risk_amount = balance * (risk_pct / 100.0)
        risk_per_unit = abs(entry_price - sl_price)
        
        if risk_per_unit == 0:
            logger.warning("Entry and SL are identical.")
            return 0.0
            
        position_size = risk_amount / risk_per_unit
        return position_size

    def check_daily_loss(self, daily_pnl: float, balance: float) -> bool:
        max_loss = balance * (settings.MAX_DAILY_LOSS_PCT / 100.0)
        return daily_pnl <= -max_loss

    def check_weekly_loss(self, weekly_pnl: float, balance: float) -> bool:
        max_loss = balance * (settings.MAX_WEEKLY_LOSS_PCT / 100.0)
        return weekly_pnl <= -max_loss

    def check_monthly_loss(self, monthly_pnl: float, balance: float) -> bool:
        max_loss = balance * (settings.MAX_MONTHLY_LOSS_PCT / 100.0)
        return monthly_pnl <= -max_loss

    def risk_reward_ratio(self, direction: str, entry_price: float, tp_price: float, sl_price: float) -> float:
        risk = abs(entry_price - sl_price)
        if risk <= 0:
            return 0.0

        if direction == "long":
            reward = tp_price - entry_price
        elif direction == "short":
            reward = entry_price - tp_price
        else:
            return 0.0

        if reward <= 0:
            return 0.0
        return reward / risk

    def validate_research(self, signal, context: dict, spread_pct: float) -> dict:
        reasons = []
        checks = 0
        score = 0

        confidence_threshold = float(settings.MIN_CONFIDENCE_TO_TRADE)
        rr_threshold = float(settings.MIN_RISK_REWARD_RATIO)

        checks += 1
        if float(signal.confidence) >= confidence_threshold:
            score += 1
        else:
            reasons.append(
                f"Confidence {signal.confidence:.2f} below minimum {confidence_threshold:.2f}."
            )

        rr = self.risk_reward_ratio(signal.direction, signal.entry_price, signal.tp, signal.sl)
        checks += 1
        if rr >= rr_threshold:
            score += 1
        else:
            reasons.append(f"Risk/Reward {rr:.2f} below minimum {rr_threshold:.2f}.")

        checks += 1
        if spread_pct <= float(settings.MAX_SPREAD_PCT):
            score += 1
        else:
            reasons.append(
                f"Spread {spread_pct:.2f}% above maximum {settings.MAX_SPREAD_PCT:.2f}% allowed."
            )

        tv_summary = context.get("tradingview_recommendation") or {}
        tv_rec = str(tv_summary.get("RECOMMENDATION", "")).upper()
        local = context.get("local_research") or {}
        local_trend = str(local.get("trend", "")).lower()
        checks += 1
        if tv_rec:
            aligned = (
                (signal.direction == "long" and "BUY" in tv_rec) or
                (signal.direction == "short" and "SELL" in tv_rec)
            )
            if aligned:
                score += 1
            else:
                reasons.append(
                    f"TradingView recommendation {tv_rec} does not align with {signal.direction.upper()} direction."
                )
        else:
            if local_trend in {"long", "short"}:
                if local_trend == signal.direction:
                    score += 1
                else:
                    reasons.append(
                        f"Local trend ({local_trend.upper()}) does not align with {signal.direction.upper()} direction."
                    )
            else:
                reasons.append("Directional confirmation unavailable (TradingView/local trend).")

        indicators = context.get("tradingview_indicators") or {}
        rsi = self._safe_float(indicators.get("RSI"))
        macd = self._safe_float(indicators.get("MACD.macd"))
        macd_signal = self._safe_float(indicators.get("MACD.signal"))
        local_rsi = self._safe_float(local.get("rsi"))
        local_macd_bias = self._safe_float(local.get("macd_bias"))
        checks += 1
        if rsi is None or macd is None or macd_signal is None:
            if local_rsi is None or local_macd_bias is None:
                reasons.append("Momentum indicators unavailable (TradingView RSI/MACD and local RSI trend).")
            else:
                if signal.direction == "long":
                    momentum_ok = 45.0 <= local_rsi <= 72.0 and local_macd_bias >= 0
                elif signal.direction == "short":
                    momentum_ok = 28.0 <= local_rsi <= 55.0 and local_macd_bias <= 0
                else:
                    momentum_ok = False

                if momentum_ok:
                    score += 1
                else:
                    reasons.append(
                        f"Local momentum not aligned (RSI={local_rsi:.1f}, MACD bias={local_macd_bias:.5f})."
                    )
        else:
            if signal.direction == "long":
                momentum_ok = 40.0 <= rsi <= 70.0 and macd >= macd_signal
            elif signal.direction == "short":
                momentum_ok = 30.0 <= rsi <= 60.0 and macd <= macd_signal
            else:
                momentum_ok = False

            if momentum_ok:
                score += 1
            else:
                reasons.append(
                    f"Momentum not aligned (RSI={rsi:.1f}, MACD={macd:.4f}, Signal={macd_signal:.4f})."
                )

        banned_terms = ["martingale", "revenge", "double down", "all in", "no stop"]
        rationale_text = str(getattr(signal, "rationale", "")).lower()
        checks += 1
        if any(term in rationale_text for term in banned_terms):
            reasons.append("Rationale indicates undisciplined risk behavior (martingale/revenge/all-in/no-stop).")
        else:
            score += 1

        score_pct = int(round((score / max(1, checks)) * 100))
        approved = score_pct >= int(settings.RESEARCH_PASS_SCORE_PCT)

        return {
            "approved": approved,
            "score_pct": score_pct,
            "checks": checks,
            "reasons": reasons,
            "risk_reward": round(rr, 2),
        }

    def check_loss_limits(self, daily_pnl: float, weekly_pnl: float, monthly_pnl: float, balance: float):
        if self.check_daily_loss(daily_pnl, balance):
            return False, "Daily loss limit reached. Trading paused for 24h."
        if self.check_weekly_loss(weekly_pnl, balance):
            return False, "Weekly loss limit reached. Reduce size and review strategy."
        if self.check_monthly_loss(monthly_pnl, balance):
            return False, "Monthly loss limit reached. Full strategy audit required."
        return True, "ok"