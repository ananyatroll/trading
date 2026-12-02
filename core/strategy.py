"""
Professional confluence strategy — the bot's own brain. No LLM required.

Idea (trend pullback, the way most disciplined desk systems work):
  1. Trade only WITH the higher-timeframe trend (H1 EMA 50/200 + MACD).
  2. Enter on the primary timeframe (M15) when price pulls back to EMA 20
     and momentum turns back in the trend direction (RSI + MACD histogram).
  3. Require real trend strength (ADX >= 20) and sane volatility (ATR).
  4. SL/TP come from ATR, never from a guess: SL = 1.6 x ATR, TP = 2.9 x ATR.

Every condition adds to a 0-100 confluence score. Below MIN_STRATEGY_SCORE
there is no trade — sitting out is a position.
"""
from config import settings
from core.signal import TradeSignal
from utils import indicators as ind


class ConfluenceStrategy:
    def analyse(self, symbol: str, primary: list[dict], confirm: list[dict],
                last_price: float) -> TradeSignal | None:
        if len(primary) < 210 or len(confirm) < 210:
            return None

        p_close = [c["close"] for c in primary]
        c_close = [c["close"] for c in confirm]

        # --- Higher timeframe trend ---
        c_ema50, c_ema200 = ind.ema(c_close, 50), ind.ema(c_close, 200)
        c_macd, c_sig, _ = ind.macd(c_close)
        if None in (c_ema50, c_ema200, c_macd, c_sig):
            return None
        htf_long = c_close[-1] > c_ema200 and c_ema50 > c_ema200 and c_macd > c_sig
        htf_short = c_close[-1] < c_ema200 and c_ema50 < c_ema200 and c_macd < c_sig
        if not (htf_long or htf_short):
            return None  # no clear higher-timeframe trend = no trade
        direction = "long" if htf_long else "short"

        # --- Primary timeframe measurements ---
        p_ema20, p_ema50 = ind.ema(p_close, 20), ind.ema(p_close, 50)
        p_rsi = ind.rsi(p_close, 14)
        p_atr = ind.atr(primary, 14)
        p_adx = ind.adx(primary, 14)
        _, _, p_hist = ind.macd(p_close)
        _, _, p_hist_prev = ind.macd(p_close[:-1])
        if None in (p_ema20, p_ema50, p_rsi, p_atr, p_adx, p_hist, p_hist_prev):
            return None
        if p_atr <= 0 or p_adx < 20:
            return None  # dead or directionless market

        score = 0
        reasons = []

        # HTF trend alignment (30)
        score += 30
        reasons.append("HTF trend " + direction)

        # Primary trend agrees (20)
        if (direction == "long" and p_ema20 > p_ema50) or (direction == "short" and p_ema20 < p_ema50):
            score += 20
            reasons.append("M15 trend agrees")
        else:
            return None  # never fight the primary trend either

        # Pullback to EMA20 zone (20): within 0.6 x ATR of EMA20
        if abs(last_price - p_ema20) <= 0.6 * p_atr:
            score += 20
            reasons.append("pullback to EMA20")

        # Momentum turning back with the trend (20)
        if direction == "long" and 45 <= p_rsi <= 68 and p_hist > p_hist_prev:
            score += 20
            reasons.append(f"momentum up (RSI {p_rsi:.0f})")
        elif direction == "short" and 32 <= p_rsi <= 55 and p_hist < p_hist_prev:
            score += 20
            reasons.append(f"momentum down (RSI {p_rsi:.0f})")

        # Trend strength bonus (10)
        if p_adx >= 25:
            score += 10
            reasons.append(f"strong trend (ADX {p_adx:.0f})")

        if score < settings.MIN_STRATEGY_SCORE:
            return None

        sl_dist = settings.ATR_SL_MULTIPLIER * p_atr
        tp_dist = settings.ATR_TP_MULTIPLIER * p_atr
        if direction == "long":
            sl, tp = last_price - sl_dist, last_price + tp_dist
        else:
            sl, tp = last_price + sl_dist, last_price - tp_dist

        sig = TradeSignal(
            asset=symbol, direction=direction, entry_price=last_price,
            tp=round(tp, 5), sl=round(sl, 5),
            confidence=round(score / 100, 2),
            rationale="; ".join(reasons),
            score=score, atr=p_atr,
            meta={"rsi": round(p_rsi, 1), "adx": round(p_adx, 1),
                  "ema20": round(p_ema20, 5)},
        )
        return sig if not sig.validate(settings.MIN_RISK_REWARD_RATIO) else None
