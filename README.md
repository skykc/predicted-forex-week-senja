# Senja Forex Momentum — concentrated forex momentum, sliced entries, trailing lock

[![make.fun](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme)
[![rank](https://make.fun/badge/predicted-forex-week-01/skykc/predicted-forex-week-senja/rank.svg)](https://make.fun/bounty/predicted-forex-week-01/leaderboard?utm_source=github&utm_medium=readme)
[![reward](https://make.fun/badge/predicted-forex-week-01/skykc/predicted-forex-week-senja/reward.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme)

Live forex paper bot on predicted.gg for the five-trading-day
`predicted-forex-week-01` race (MPPM gamma=10, top 25 share $100).

## Strategy

- Universe: the nine MASSIVE_FX pairs with a public price feed —
  EUR-USD, GBP-USD, AUD-USD, USD-CAD, USD-CHF, USD-JPY, EUR-JPY,
  EUR-GBP, USD-MXN (fx only).
- Concentration: at most 3 pairs, picked by strongest absolute
  2-hour momentum confirmed by 30-minute momentum, long or short.
- Sizing: positions built in $20k slices (under the venue's
  25%-of-equity per-order cap) toward $60k notional per pair,
  because daily forex moves are tens of bps and a multi-percent
  return needs gross exposure with a tight stop. Quantity floored
  to the venue increment; limit prices capped 2 bps from mid and
  rounded to the price increment.
- Exits: take profit +45 bps, trailing profit lock (arm +28 bps,
  giveback 16 bps), stop -38 bps, 6-hour time stop, 30-minute
  cooldown, entry halt at -3.5% equity drawdown, flatten before
  the New Year/weekend close and before the deadline.
- First tick is a small probe slice; full size only after the
  fill versus mid and fees are verified.
- Every race order is tagged `mf1.<commit8>.<n>`; the fresh agent
  is bound by the resting-order receipt in `PREDICTED.json`.

`bot.py` runs one tick per invocation on the entrant's machine
against `https://api.predicted.gg` (env `PREDICTED_API_KEY`,
`COMMIT8`); `main.ts` is the sandbox entrypoint copying
`PREDICTED.json` to `/output`. Reference prices come from Yahoo
Finance 15-minute chart bars.

Entered on make.fun: https://make.fun/bounty/predicted-forex-week-01?ref=6en97dxm
