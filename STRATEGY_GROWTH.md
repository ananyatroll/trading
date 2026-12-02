# Growth Strategy: $10 → $1,000 in a month

**Read this before enabling it.** $10 → $1,000 is 100x: +23.3% per
trading day, or +216% per week, compounded. No strategy does that
reliably. At a strong 60% win rate and 1.8 R:R, even risking a reckless
10% per trade takes ~70 trades of clean compounding to get there. The
most likely outcome of forcing this target is a blown account. This
profile is the least-suicidal structure for the attempt: it maximises
the chance of a miracle run while making the walk-away rules automatic.
A genuinely good month on this plan is $10 → $40–$80. Treat anything
above that as a tail event, not a plan.

## Enable it

In `.env`:

```
ACCOUNT_PROFILE=growth
```

Use an **Exness Cent account**. On a standard account the minimum
0.01 lot risks $1.50 (EURUSD, 15-pip stop) or $3.00 (XAUUSD, $3 stop) —
15–30% of a $10 account on a single trade. Position sizing is
mathematically impossible there. A cent account displays your $10 as
1,000 USC and makes the ladder below workable. The ladder is defined in
multiples of the starting balance, so it works in either unit.

**Set the anchor before the first growth run.** In `.env`, set
`GROWTH_START_BALANCE` to your real starting balance in the same unit
as equity: `10` for a $10 standard account, `1000` for $10 on a Cent
account. An explicit value always wins over the stored anchor, so it
also repairs a ladder that already auto-anchored wrongly. If you leave
it at `0`, the bot auto-anchors to the first equity it sees — a top-up,
or the $10,000 paper balance — and every phase boundary is wrong until
you delete `state/bot_state.json` and restart. Check it with
`python agent_cli.py growth`, which now reports `start_balance_source`
(`env` or `auto`).

## The ladder (implemented in `core/growth.py`)

| Phase | Account (multiple of start) | Example ($10 start) | Risk / trade | Max trades / day |
|---|---|---|---|---|
| P1 Survival | 1x – 3x | $10 – $30 | 5% | 2 |
| P2 Momentum | 3x – 10x | $30 – $100 | 5% | 2 |
| P3 Compounding | 10x – 35x | $100 – $350 | 3% | 2 |
| P4 Run | 35x – 100x | $350 – $1,000 | 2% | 3 |
| Target reached | 100x + | $1,000 + | 1% forever | 3 |

Risk steps **down** as the account grows — the opposite of what blown
accounts do. Phases are computed from current equity on every scan, so
falling back a phase (and its risk) is automatic.

## Rules the code enforces in growth mode

- **One symbol:** XAUUSD (`GROWTH_SYMBOL`). One market, learned well.
- **Session only:** London / New York overlap, 12:30–16:30 UTC
  (15:30–19:30 EAT), when gold actually moves.
- **Stricter gate:** ensemble agreement ≥ 65% (standard profile: 58%),
  plus the usual HTF agreement, Qwen review, spread and ATR checks.
- **Daily kill:** −10% from the day's starting equity → no more trades
  that day. (The standard profile's permanent −3% daily halt does not
  apply here; drawdown 15% and 3-consecutive-loss halts still do.)
- **Trade cap:** per phase, above. No signal = no trade, even on day 29.
- **Position care stays on:** break-even at +1R, ATR trailing at +1.5R.
  The ladder compounds by letting winners run, not by closing early.

## Check where you are

```
python agent_cli.py growth            # phase, multiple, risk %, trades today
python agent_cli.py growth --equity 250
```

## When to stop entirely

- Two consecutive days hitting the −10% kill rule in P1: the market is
  not offering what this profile needs. Pause for the week.
- You reach the target: the profile already drops you to 1% risk.
  Withdraw the profit above your original stake at the first chance —
  a target reached and kept beats a target visited.
