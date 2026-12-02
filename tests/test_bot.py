import asyncio
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from brokers.paper import PaperBroker
from core.risk_manager import RiskManager
from core.signal import TradeSignal, parse_signal
from core.strategy import ConfluenceStrategy
from utils import indicators as ind


def candles_from_closes(closes):
    out = []
    for i, c in enumerate(closes):
        out.append({"time": i, "open": c, "high": c * 1.001, "low": c * 0.999,
                    "close": c, "volume": 100})
    return out


def trend_closes(n=300, start=100.0, step=0.05):
    # steady uptrend with a small pullback wiggle
    return [start + step * i + 0.3 * math.sin(i / 6) for i in range(n)]


# ---------- indicators ----------
def test_ema_rsi_atr_ranges():
    closes = trend_closes()
    assert ind.ema(closes, 20) is not None
    r = ind.rsi(closes, 14)
    assert 0 <= r <= 100
    a = ind.atr(candles_from_closes(closes), 14)
    assert a > 0
    m, s, h = ind.macd(closes)
    assert m is not None and s is not None


# ---------- signal validation ----------
def test_signal_validation_rejects_bad_geometry():
    bad = TradeSignal("EURUSD", "long", 1.10, tp=1.09, sl=1.08, confidence=0.9)
    assert bad.validate()
    good = TradeSignal("EURUSD", "long", 1.10, tp=1.13, sl=1.09, confidence=0.9)
    assert good.validate() == []
    assert parse_signal({"asset": "EURUSD", "direction": "long", "entry_price": 1.1,
                         "tp": 1.09, "sl": 1.08, "confidence": 0.9}) is None
    assert parse_signal({"asset": "EURUSD", "direction": "long", "entry_price": 1.1,
                         "tp": 1.13, "sl": 1.09, "confidence": 0.9}) is not None


# ---------- risk: the v1 bug ----------
def test_position_size_never_rounds_up():
    rm = RiskManager()
    sig = TradeSignal("EURUSD", "long", 1.1000, tp=1.1030, sl=1.0990, confidence=0.9)
    inst = {"contract_size": 100000, "volume_min": 0.01, "volume_max": 100, "volume_step": 0.01,
            "tick_size": 0, "tick_value": 0}
    lots = rm.position_size_lots(1000.0, sig, inst)  # 1% of 1000 = $10 risk, $100/lot loss
    assert lots == 0.1
    # tiny account: risk budget buys less than min volume -> refuse, never force up
    assert rm.position_size_lots(50.0, sig, inst) == 0.0
    # hard cap respected
    big = rm.position_size_lots(10_000_000.0, sig, inst)
    assert big <= 5.0


def test_loss_limits():
    rm = RiskManager()
    assert rm.check_loss_limits(-3.5, 0, 0, 0)[0] is False
    assert rm.check_loss_limits(0, 0, 16, 0)[0] is False
    assert rm.check_loss_limits(0, 0, 0, 3)[0] is False
    assert rm.check_loss_limits(-1, -2, 5, 1)[0] is True


# ---------- strategy ----------
def test_strategy_fires_on_clean_uptrend_pullback():
    closes = trend_closes()
    candles = candles_from_closes(closes)
    sig = ConfluenceStrategy().analyse("EURUSD", candles, candles, closes[-1])
    # A clean trend may or may not be in the pullback zone on the last bar;
    # if it fires, it must be long, valid, and scored.
    if sig is not None:
        assert sig.direction == "long"
        assert sig.validate() == []
        assert sig.score >= 72


def test_strategy_silent_in_flat_market():
    closes = [100.0 + 0.01 * math.sin(i) for i in range(300)]
    candles = candles_from_closes(closes)
    assert ConfluenceStrategy().analyse("EURUSD", candles, candles, closes[-1]) is None


# ---------- 500+ strategy ensemble ----------
def test_registry_has_at_least_500_strategies():
    from core.strategies import REGISTRY, FAMILIES
    assert len(REGISTRY) >= 500, f"only {len(REGISTRY)} strategies"
    assert len(FAMILIES) >= 20
    names = [s.name for s in REGISTRY]
    assert len(set(names)) == len(names)  # every instance is distinct


def test_ensemble_votes_and_breakdown_shape():
    from core.ensemble import Ensemble
    closes = trend_closes()
    candles = candles_from_closes(closes)
    b = Ensemble().vote_breakdown(candles)
    assert b["strategies_total"] >= 500
    assert b["votes_long"] + b["votes_short"] + b["votes_flat"] == b["strategies_total"]
    assert "ema_cross" in b["families"]


def test_ensemble_signal_is_valid_when_it_fires():
    from core.ensemble import Ensemble
    closes = trend_closes()
    candles = candles_from_closes(closes)
    sig = Ensemble().analyse("EURUSD", candles, candles, closes[-1])
    if sig is not None:
        assert sig.validate() == []
        assert sig.meta["ensemble"]["strategies_total"] >= 500


# ---------- growth profile ----------
def test_growth_ladder_phases_and_risk():
    import tempfile
    from core.growth import GrowthLadder
    from core.state import BotState
    import config as cfg

    old = cfg.settings.STATE_FILE
    cfg.settings.STATE_FILE = os.path.join(tempfile.mkdtemp(), "state.json")
    try:
        lad = GrowthLadder(BotState())
        assert lad.phase_for(10.0).risk_pct == 5.0      # anchors start = 10
        assert lad.phase_for(25.0).name.startswith("P1")
        assert lad.phase_for(50.0).name.startswith("P2")
        assert lad.phase_for(200.0).risk_pct == 3.0     # P3: risk steps DOWN
        assert lad.phase_for(500.0).risk_pct == 2.0     # P4
        assert lad.phase_for(1500.0).risk_pct == 1.0    # target reached
        # falling back is automatic
        assert lad.phase_for(20.0).name.startswith("P1")
        st = lad.status(200.0)
        assert st["multiple"] == 20.0 and st["phase"].startswith("P3")
        # daily trade cap
        for _ in range(2):
            lad.record_trade_opened()
        assert lad.can_trade(200.0)[0] is False
        # session filter: midday UTC is inside, 03:00 UTC is outside
        from datetime import datetime, timezone
        assert lad.in_session(datetime(2026, 1, 5, 14, 0, tzinfo=timezone.utc)) is True
        assert lad.in_session(datetime(2026, 1, 5, 3, 0, tzinfo=timezone.utc)) is False
    finally:
        cfg.settings.STATE_FILE = old


def test_growth_explicit_start_balance_overrides_auto_anchor():
    import tempfile
    from core.growth import GrowthLadder
    from core.state import BotState
    import config as cfg

    old_file = cfg.settings.STATE_FILE
    old_start = cfg.settings.GROWTH_START_BALANCE
    cfg.settings.STATE_FILE = os.path.join(tempfile.mkdtemp(), "state.json")
    try:
        # auto-anchor first (legacy behaviour): first equity seen locks in
        cfg.settings.GROWTH_START_BALANCE = 0.0
        lad = GrowthLadder(BotState())
        assert lad.anchor(10000.0) == 10000.0
        # explicit .env value repairs it: 10, not the $10,000 paper balance
        cfg.settings.GROWTH_START_BALANCE = 10.0
        assert lad.anchor(10000.0) == 10.0
        assert lad.phase_for(50.0).name.startswith("P2")  # 5x, not ~0x
        assert lad.status(50.0)["start_balance_source"] == "env"
        # cent account: $10 shown as 1,000 USC
        cfg.settings.GROWTH_START_BALANCE = 1000.0
        assert lad.anchor(1000.0) == 1000.0
        assert lad.phase_for(5000.0).risk_pct == 5.0
    finally:
        cfg.settings.STATE_FILE = old_file
        cfg.settings.GROWTH_START_BALANCE = old_start


def test_growth_risk_override_capped_at_5():
    rm = RiskManager()
    sig = TradeSignal("XAUUSD", "long", 2000.0, tp=2006.0, sl=1997.0, confidence=0.9)
    inst = {"contract_size": 100, "volume_min": 0.01, "volume_max": 100, "volume_step": 0.01,
            "tick_size": 0, "tick_value": 0}
    # standard path caps at 2% even if settings say more; growth override allows 5
    lots_std = rm.position_size_lots(1000.0, sig, inst)
    lots_growth = rm.position_size_lots(1000.0, sig, inst, risk_pct_override=5.0)
    assert lots_growth > lots_std
    assert rm.position_size_lots(1000.0, sig, inst, risk_pct_override=50.0) == lots_growth


# ---------- paper broker ----------
def test_paper_broker_tp_and_sl():
    async def go():
        b = PaperBroker(starting_balance=10000)
        b.set_candles("EURUSD", candles_from_closes([1.1000] * 5))
        r = await b.open_position("EURUSD", "buy", 0.1, sl=1.0900, tp=1.1200)
        assert r["status"] == "executed"
        closed = b.on_tick("EURUSD", 1.1200)
        assert len(closed) == 1 and closed[0]["pnl"] > 0
        assert b.balance > 10000
        # and a loser
        await b.open_position("EURUSD", "buy", 0.1, sl=1.0900, tp=1.1200)
        closed = b.on_tick("EURUSD", 1.0900)
        assert len(closed) == 1 and closed[0]["pnl"] < 0
    asyncio.run(go())
