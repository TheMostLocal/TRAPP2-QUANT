# TRAPP2-QUANT — the intraday / short-horizon quant book (z163)

A second, separate paper book next to the swing bot (TRAPP2-BOT): many small, short-horizon trades judged by
statistics, not anecdotes. It borrows the two families the request named — **statistical arbitrage** (Medallion:
many small mean-reversion bets) and **ETF arbitrage** (Jane Street: an ETF converges to its basket) — plus
intraday momentum for breadth across the day.

| Strategy | Family | Holds | Edge it looks for |
|---|---|---|---|
| `sector_reversion` | stat-arb | ≤ 30 min | a stock's 10-minute move against its sector ETF, net of beta, at z ≥ 2.5 — faded |
| `etf_arb` | ETF arbitrage | ≤ 10 min | a sector ETF lagging its own holdings (State Street daily weights) by > 2.5× the round-trip cost, two minutes running |
| `opening_range` | momentum | to the close | a clean break of the first 15 minutes' range before 1130 ET |

**Data, best first:** Alpaca websocket (feed `sip` with Algo Trader Plus — every exchange, real time, unlimited
symbols; `iex` free — IEX only, 30 symbols) → Alpaca REST snapshots every 4 s for everything else and for all names
whenever the stream is silent > 10 s → Finnhub websocket trades (optional `FINNHUB_KEY`). Stale data (> 30 s) is never traded.

**Execution:** market orders on the Alpaca **paper** account (same keys) — real fills against real quotes. Strategies
not yet proven run in **shadow** (same signals, simulated fills at the far quote + slippage, separate statistics).

**The paper lock (z321)** (`quant/paper_only.py`): every order, cancel and close goes out through one function that
refuses anything but `https://paper-api.alpaca.markets`, a key that looks like a live one (`AK…`), and any redirect. A wrong
address or key stops the job at the start with `PAPER LOCK` in the log. No setting, secret or variable turns it off: trading
real money would take a change to that file in a pull request Collin merges.

**The strategy lab, v2 (z180)** (`quant/lab.py`, nightly after the gate): 60 sessions of real 1-minute bars, every
strategy x parameter variant x segment (liquidity, time of day, side, sector, official quad), trained on the first 40
sessions and tested on the last 20 - **judged by session, not by trade** (trades on one day share one market: a
cluster-robust standard error with the sessions as clusters, Student t with sessions - 1 df), false-discovery control
(Benjamini-Hochberg, q <= 10 %). Live needs training evidence of its own (clustered t >= 1), >= 12 / 8 sessions with
trades, >= 0.5 bps a trade out of sample and a positive result without its best day; a quad segment also needs the
quad to vary inside both halves, and trades live only while TRAPP2-1's regime certainty is dialed in and the two quads
agree. `models.json` carries `labVersion: 2`; the engine ignores approvals from an older lab.

**The market tape (z202)** (`quant/tape.py`): every signal carries the market it fired in - `mkt`, the sell-off read
as known at the open (six of TRAPP2-ANALYTICS' Today's Trends criteria from TRAPP2-1's daily ^GSPC / ^VIX / HYG:
calm / pressure / selloff) and `spx`, SPY against its prior close at that minute (dn / flat / up). Both are lab
segments, computed the same way live and for every past session; a `mkt:` segment counts only where the state varied
inside both halves. The live Today's Trends read is recorded on each trade (`mktNow`), and the summary reports every
mode's record by market (`byMarket`). Nothing is tilted by assumption - a strategy trades a market state only once
the lab approves it there.

**The quality gate** (`quant/backtest.py`, nightly): the last 10 sessions of real 1-minute bars through the same engine;
a strategy trades live only with ≥ 200 trades, expectancy ≥ 0.5 bps net of costs and t ≥ 2.

**Risk:** 0.15 % of capital lost at a stop; ≤ 5 % per position, ≤ 25 positions, ≤ 150 % gross; entries 0940–1540 ET,
flat at 1555 ET; no new entries after −1.5 % on the day; spread ≤ 8 bps, price ≥ $5.

**Hosting:** GitHub Actions (free): `engine.yml` 0920 ET → close in chained 345-minute jobs, open positions handed over in
`data/quant/open.json`. For no limits: `deploy/Dockerfile` or `deploy/quant.service` on a small VPS in us-east.

**Statistics** (`quant/stats.py`): win rate with its 95 % interval, one-sided test against Medallion's 50.75 %, expectancy
in bps net of costs, profit factor, t-stat. Rule of thumb: ~4,300 trades to show 52 % beats 50.75 %; ~375 for 55 %.

Tests: `python -m unittest discover -s tests`.
