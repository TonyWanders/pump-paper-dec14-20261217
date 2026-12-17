# Second-Wave Breadth Pyramid

Deterministic paper-trading bot for the make.fun Pump.fun 6H Paper
Sprint (Dec 14) bounty. It trades 10 SOL of paper money on a live
6-hour Pump.fun replay, ranked by net PnL after fees. Free entry,
top 10 paid.

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/TonyWanders/pump-paper-dec14-20261217/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/TonyWanders/pump-paper-dec14-20261217/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)

Bounty: https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2

## How it trades

Most fresh launches die, fees run about 1.25 percent a side, and fills
land 2 slots late, so sniping every launch bleeds. This bot skips the
launch scramble and waits for a young coin to prove itself: at least
6 SOL of real reserves, at least 10 distinct buyers, a buy-led tape,
no creator sell, and a price not yet vertical. It probes with
0.125 SOL, then pyramids into strength in capped steps (at most
1.8 SOL into one coin) while breadth keeps growing. Exits are
mechanical: a 20 percent hard stop, a trailing stop once the peak is
up 40 percent, creator-sell and tape-flip exits, a harvest near
graduation, and time stops. Late in the window the entry bar relaxes
in two steps so the 20-coin round-trip guardrail is paced, and
everything is flattened near the end.

The bot is deterministic: no clock, no randomness, no network. Every
decision comes from the batch stream, so two executions produce
identical orders. Entrypoint is `main.py`, using the vendored Python
SDK shim in `vendor/makefun_bot.py`.
