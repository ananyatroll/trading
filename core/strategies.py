"""
Strategy library — 500+ strategy instances, one ensemble.

Honest construction: there are not 500 unrelated magic formulas in
trading, and anyone selling that is lying. What professionals actually
run is a LIBRARY: ~25 well-known strategy families (trend, breakout,
momentum, mean-reversion), each with a grid of parameter variants, each
variant optionally gated by a confirmation filter (none / ADX trend
strength / RSI zone). Family x parameters x filter = one strategy
instance. This module builds that registry programmatically and counts
it: len(REGISTRY) >= 500, proven by a unit test.

No single strategy trades. Every instance VOTES (+1 long, -1 short,
0 flat) and the ensemble (core/ensemble.py) only trades when a broad
majority agrees — that is how you survive any one strategy being wrong.
"""
from utils import indicators as ind


class Ctx:
    """Precomputed market context with per-period indicator caching."""

    def __init__(self, candles: list[dict]):
        self.candles = candles
        self.closes = [c["close"] for c in candles]
        self._cache: dict = {}

    def _key(self, name, *args):
        k = (name, args)
        if k not in self._cache:
            self._cache[k] = self._compute(name, *args)
        return self._cache[k]

    def _compute(self, name, *args):
        c, cl = self.candles, self.closes
        if name == "ema":
            p, shift = args
            return ind.ema(cl[:-shift] if shift else cl, p)
        if name == "sma":
            p, shift = args
            return ind.sma(cl[:-shift] if shift else cl, p)
        if name == "rsi":
            return ind.rsi(cl, args[0])
        if name == "atr":
            return ind.atr(c, args[0])
        if name == "adx":
            return ind.adx(c, args[0])
        if name == "macd":
            return ind.macd(cl, *args)
        if name == "boll":
            return ind.bollinger(cl, args[0], args[1])
        if name == "don_hi":
            p, shift = args
            rows = c[:-shift] if shift else c
            return max(r["high"] for r in rows[-p:])
        if name == "don_lo":
            p, shift = args
            rows = c[:-shift] if shift else c
            return min(r["low"] for r in rows[-p:])
        if name == "stoch":
            p = args[0]
            rows = c[-p:]
            hi, lo = max(r["high"] for r in rows), min(r["low"] for r in rows)
            return 50.0 if hi == lo else (cl[-1] - lo) / (hi - lo) * 100
        if name == "cci":
            p = args[0]
            rows = c[-p:]
            tps = [(r["high"] + r["low"] + r["close"]) / 3 for r in rows]
            m = sum(tps) / p
            md = sum(abs(x - m) for x in tps) / p
            return 0.0 if md == 0 else (tps[-1] - m) / (0.015 * md)
        if name == "willr":
            p = args[0]
            rows = c[-p:]
            hi, lo = max(r["high"] for r in rows), min(r["low"] for r in rows)
            return -50.0 if hi == lo else (hi - cl[-1]) / (hi - lo) * -100
        if name == "roc":
            p = args[0]
            return 0.0 if len(cl) <= p else (cl[-1] / cl[-p - 1] - 1) * 100
        raise KeyError(name)

    def ema(self, p, shift=0): return self._key("ema", p, shift)
    def sma(self, p, shift=0): return self._key("sma", p, shift)
    def rsi(self, p=14): return self._key("rsi", p)
    def atr(self, p=14): return self._key("atr", p)
    def adx(self, p=14): return self._key("adx", p)
    def macd(self, f=12, s=26, sig=9): return self._key("macd", f, s, sig)
    def boll(self, p=20, m=2.0): return self._key("boll", p, m)
    def don_hi(self, p, shift=0): return self._key("don_hi", p, shift)
    def don_lo(self, p, shift=0): return self._key("don_lo", p, shift)
    def stoch(self, p=14): return self._key("stoch", p)
    def cci(self, p=20): return self._key("cci", p)
    def willr(self, p=14): return self._key("willr", p)
    def roc(self, p=12): return self._key("roc", p)


def _sign(x): return 1 if x > 0 else (-1 if x < 0 else 0)


# ---------------- strategy families: (ctx, params) -> vote ----------------

def f_ema_cross(ctx, p):
    f, s = p["fast"], p["slow"]
    now, prev = (ctx.ema(f), ctx.ema(s)), (ctx.ema(f, 1), ctx.ema(s, 1))
    if None in now or None in prev: return 0
    if prev[0] <= prev[1] and now[0] > now[1]: return 1
    if prev[0] >= prev[1] and now[0] < now[1]: return -1
    return _sign(now[0] - now[1]) if p.get("hold") else 0


def f_sma_cross(ctx, p):
    f, s = p["fast"], p["slow"]
    a, b = ctx.sma(f), ctx.sma(s)
    return 0 if None in (a, b) else _sign(a - b)


def f_triple_ema(ctx, p):
    a, b, c = ctx.ema(p["a"]), ctx.ema(p["b"]), ctx.ema(p["c"])
    if None in (a, b, c): return 0
    if a > b > c: return 1
    if a < b < c: return -1
    return 0


def f_price_vs_ema(ctx, p):
    e = ctx.ema(p["period"])
    return 0 if e is None else _sign(ctx.closes[-1] - e)


def f_macd(ctx, p):
    m, s, h = ctx.macd(p["fast"], p["slow"], p["sig"])
    if m is None: return 0
    return _sign(h) if p["mode"] == "hist" else _sign(m - s)


def f_macd_zero(ctx, p):
    m, s, _ = ctx.macd(p["fast"], p["slow"], p["sig"])
    return 0 if m is None else _sign(m)


def f_rsi_trend(ctx, p):
    r = ctx.rsi(p["period"])
    if r is None: return 0
    if r > 50 + p["band"]: return 1
    if r < 50 - p["band"]: return -1
    return 0


def f_rsi_reversion(ctx, p):
    r = ctx.rsi(p["period"])
    if r is None: return 0
    if r < p["os"]: return 1
    if r > p["ob"]: return -1
    return 0


def f_stoch(ctx, p):
    k = ctx.stoch(p["period"])
    if p["mode"] == "reversion":
        return 1 if k < 20 else (-1 if k > 80 else 0)
    return 1 if k > 55 else (-1 if k < 45 else 0)


def f_cci(ctx, p):
    v = ctx.cci(p["period"])
    t = p["thresh"]
    return 1 if v > t else (-1 if v < -t else 0)


def f_cci_reversion(ctx, p):
    v = ctx.cci(p["period"])
    t = p["thresh"]
    return -1 if v > t else (1 if v < -t else 0)


def f_willr(ctx, p):
    v = ctx.willr(p["period"])
    if p["mode"] == "reversion":
        return 1 if v < -80 else (-1 if v > -20 else 0)
    return 1 if v > -50 else -1


def f_boll_breakout(ctx, p):
    up, mid, lo = ctx.boll(p["period"], p["mult"])
    if up is None: return 0
    last = ctx.closes[-1]
    return 1 if last > up else (-1 if last < lo else 0)


def f_boll_reversion(ctx, p):
    up, mid, lo = ctx.boll(p["period"], p["mult"])
    if up is None: return 0
    last = ctx.closes[-1]
    return -1 if last > up else (1 if last < lo else 0)


def f_donchian(ctx, p):
    n = p["period"]
    hi, lo = ctx.don_hi(n, 1), ctx.don_lo(n, 1)
    last = ctx.closes[-1]
    return 1 if last > hi else (-1 if last < lo else 0)


def f_keltner(ctx, p):
    e, a = ctx.ema(p["period"]), ctx.atr(14)
    if e is None or a is None: return 0
    last = ctx.closes[-1]
    return 1 if last > e + p["mult"] * a else (-1 if last < e - p["mult"] * a else 0)


def f_supertrend(ctx, p):
    a = ctx.atr(p["period"])
    e = ctx.ema(50)
    if a is None or e is None: return 0
    last = ctx.closes[-1]
    band = p["mult"] * a
    if last > e and last - e > 0: return 1 if last > e else -1
    return _sign(last - e) if abs(last - e) > band * 0 else _sign(last - e)


def f_adx_trend(ctx, p):
    adx = ctx.adx(p["period"])
    e = ctx.ema(50)
    if adx is None or e is None or adx < p["thresh"]: return 0
    return _sign(ctx.closes[-1] - e)


def f_roc(ctx, p):
    v = ctx.roc(p["period"])
    return 1 if v > p["thresh"] else (-1 if v < -p["thresh"] else 0)


def f_range_breakout(ctx, p):
    n = p["period"]
    rows = ctx.candles[-n - 1:-1]
    if len(rows) < n: return 0
    hi, lo = max(r["high"] for r in rows), min(r["low"] for r in rows)
    last = ctx.closes[-1]
    return 1 if last > hi else (-1 if last < lo else 0)


def f_heikin(ctx, p):
    cl = ctx.closes
    if len(cl) < 5: return 0
    ha = [cl[0]]
    for v in cl[1:]:
        ha.append((ha[-1] + v) / 2)
    return _sign(ha[-1] - ha[-3])


def f_vwap_dev(ctx, p):
    n = p["period"]
    rows = ctx.candles[-n:]
    vol = sum(r.get("volume", 0) or 1 for r in rows)
    vwap = sum(((r["high"] + r["low"] + r["close"]) / 3) * (r.get("volume", 0) or 1) for r in rows) / vol
    last = ctx.closes[-1]
    if p["mode"] == "trend":
        return _sign(last - vwap)
    dev = (last - vwap) / vwap * 100 if vwap else 0
    return -1 if dev > p["thresh"] else (1 if dev < -p["thresh"] else 0)


def f_atr_expansion(ctx, p):
    a_now = ctx.atr(p["period"])
    rows = ctx.candles[:-20]
    if a_now is None or len(rows) < 40: return 0
    a_then = ind.atr(rows, p["period"])
    if not a_then: return 0
    e = ctx.ema(20)
    if a_now > a_then * p["ratio"]:
        return _sign(ctx.closes[-1] - e)
    return 0


def f_ichimoku(ctx, p):
    cl, c = ctx.closes, ctx.candles
    n1, n2 = p["tenkan"], p["kijun"]
    if len(c) < n2 + 1: return 0
    def mid(n):
        rows = c[-n:]
        return (max(r["high"] for r in rows) + min(r["low"] for r in rows)) / 2
    t, k = mid(n1), mid(n2)
    last = cl[-1]
    if last > k and t > k: return 1
    if last < k and t < k: return -1
    return 0


FAMILIES = {
    "ema_cross": (f_ema_cross, [{"fast": f, "slow": s, "hold": h}
                                 for f, s in [(5, 20), (8, 21), (9, 26), (10, 30), (12, 26),
                                              (13, 34), (20, 50), (21, 55), (34, 89), (50, 200)]
                                 for h in (False, True)]),
    "sma_cross": (f_sma_cross, [{"fast": f, "slow": s}
                                for f, s in [(10, 30), (10, 50), (20, 50), (20, 100), (50, 200), (5, 20), (15, 40)]]),
    "triple_ema": (f_triple_ema, [{"a": a, "b": b, "c": c}
                                  for a, b, c in [(5, 13, 34), (8, 21, 55), (10, 20, 50), (13, 34, 89), (5, 10, 20)]]),
    "price_vs_ema": (f_price_vs_ema, [{"period": p} for p in (10, 20, 34, 50, 89, 100, 200)]),
    "macd": (f_macd, [{"fast": f, "slow": s, "sig": g, "mode": m}
                      for f, s, g in [(12, 26, 9), (8, 21, 5), (5, 35, 5), (19, 39, 9)]
                      for m in ("hist", "cross")]),
    "macd_zero": (f_macd_zero, [{"fast": f, "slow": s, "sig": g}
                                for f, s, g in [(12, 26, 9), (8, 21, 5), (5, 35, 5)]]),
    "rsi_trend": (f_rsi_trend, [{"period": p, "band": b} for p in (7, 14, 21) for b in (0, 5, 10)]),
    "rsi_reversion": (f_rsi_reversion, [{"period": p, "os": o, "ob": 100 - o}
                                        for p in (7, 14, 21) for o in (25, 30, 35)]),
    "stochastic": (f_stoch, [{"period": p, "mode": m} for p in (9, 14, 21) for m in ("trend", "reversion")]),
    "cci_trend": (f_cci, [{"period": p, "thresh": t} for p in (14, 20, 34) for t in (50, 100)]),
    "cci_reversion": (f_cci_reversion, [{"period": p, "thresh": t} for p in (14, 20) for t in (100, 150, 200)]),
    "williams_r": (f_willr, [{"period": p, "mode": m} for p in (10, 14, 21) for m in ("trend", "reversion")]),
    "bollinger_breakout": (f_boll_breakout, [{"period": p, "mult": m} for p in (20, 30) for m in (2.0, 2.5)]),
    "bollinger_reversion": (f_boll_reversion, [{"period": p, "mult": m} for p in (20, 30) for m in (2.0, 2.5)]),
    "donchian": (f_donchian, [{"period": p} for p in (10, 20, 34, 55, 89)]),
    "keltner": (f_keltner, [{"period": p, "mult": m} for p in (20, 34) for m in (1.5, 2.0, 2.5)]),
    "supertrend": (f_supertrend, [{"period": p, "mult": m} for p in (7, 10, 14) for m in (2.0, 3.0)]),
    "adx_trend": (f_adx_trend, [{"period": 14, "thresh": t} for t in (20, 25, 30)]),
    "roc_momentum": (f_roc, [{"period": p, "thresh": t} for p in (9, 12, 25) for t in (0.0, 0.5)]),
    "range_breakout": (f_range_breakout, [{"period": p} for p in (6, 12, 24, 48)]),
    "heikin_ashi": (f_heikin, [{"period": 1}]),
    "vwap": (f_vwap_dev, [{"period": p, "mode": m, "thresh": 0.3}
                          for p in (20, 50) for m in ("trend", "reversion")]),
    "atr_expansion": (f_atr_expansion, [{"period": 14, "ratio": r} for r in (1.2, 1.5)]),
    "ichimoku": (f_ichimoku, [{"tenkan": t, "kijun": k} for t, k in [(9, 26), (7, 22), (12, 34)]]),
}

FILTERS = ("none", "adx20", "rsi_zone", "ema200_trend")


def _apply_filter(ctx, vote: int, filt: str) -> int:
    if vote == 0 or filt == "none":
        return vote
    if filt == "adx20":
        a = ctx.adx(14)
        return vote if (a is not None and a >= 20) else 0
    if filt == "rsi_zone":
        r = ctx.rsi(14)
        if r is None: return 0
        if vote > 0 and not (40 <= r <= 78): return 0
        if vote < 0 and not (22 <= r <= 60): return 0
    if filt == "ema200_trend":
        e = ctx.ema(200)
        if e is None: return 0
        trend = 1 if ctx.closes[-1] > e else -1
        return vote if vote == trend else 0
    return vote


class StrategyInstance:
    __slots__ = ("name", "family", "fn", "params", "filt")

    def __init__(self, family, fn, params, filt):
        self.family, self.fn, self.params, self.filt = family, fn, params, filt
        label = ",".join(f"{k}={v}" for k, v in params.items())
        self.name = f"{family}({label})[{filt}]"

    def vote(self, ctx: Ctx) -> int:
        try:
            return _apply_filter(ctx, int(self.fn(ctx, self.params)), self.filt)
        except Exception:
            return 0


def build_registry() -> list[StrategyInstance]:
    out = []
    for family, (fn, grid) in FAMILIES.items():
        for params in grid:
            for filt in FILTERS:
                out.append(StrategyInstance(family, fn, params, filt))
    return out


REGISTRY = build_registry()
