"""Pure-python indicators. No pandas, no TA-Lib — easy to test, easy to audit."""


def ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    k = 2 / (period + 1)
    out = sum(values[:period]) / period
    for v in values[period:]:
        out = v * k + out * (1 - k)
    return out


def sma(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(abs(min(d, 0.0)))
    ag, al = sum(gains) / period, sum(losses) / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + abs(min(d, 0.0))) / period
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def atr(candles: list[dict], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period


def macd(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9):
    """Returns (macd_line, signal_line, histogram) or (None, None, None)."""
    if len(closes) < slow + signal:
        return None, None, None

    def ema_series(values, period):
        k = 2 / (period + 1)
        out = [sum(values[:period]) / period]
        for v in values[period:]:
            out.append(v * k + out[-1] * (1 - k))
        return out

    ef, es = ema_series(closes, fast), ema_series(closes, slow)
    offset = slow - fast
    line = [ef[i + offset] - es[i] for i in range(len(es))]
    if len(line) < signal:
        return None, None, None
    sig = ema_series(line, signal)
    return line[-1], sig[-1], line[-1] - sig[-1]


def adx(candles: list[dict], period: int = 14) -> float | None:
    """Simplified Wilder ADX — trend strength 0..100."""
    if len(candles) < period * 2 + 1:
        return None
    pdm, mdm, trs = [], [], []
    for i in range(1, len(candles)):
        up = candles[i]["high"] - candles[i - 1]["high"]
        dn = candles[i - 1]["low"] - candles[i]["low"]
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))

    def smooth(xs):
        out = [sum(xs[:period])]
        for x in xs[period:]:
            out.append(out[-1] - out[-1] / period + x)
        return out

    sp, sm, st = smooth(pdm), smooth(mdm), smooth(trs)
    dx = []
    for i in range(len(st)):
        if st[i] == 0:
            continue
        pdi, mdi = 100 * sp[i] / st[i], 100 * sm[i] / st[i]
        if pdi + mdi > 0:
            dx.append(100 * abs(pdi - mdi) / (pdi + mdi))
    if len(dx) < period:
        return None
    return sum(dx[-period:]) / period


def bollinger(closes: list[float], period: int = 20, mult: float = 2.0):
    if len(closes) < period:
        return None, None, None
    mid = sum(closes[-period:]) / period
    var = sum((c - mid) ** 2 for c in closes[-period:]) / period
    sd = var ** 0.5
    return mid + mult * sd, mid, mid - mult * sd
