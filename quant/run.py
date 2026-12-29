# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   quant/run.py
#  Start the engine for one job: today's universe (rebuilt if it isn't from today), the feeds, and a time budget
#  (QUANT_BUDGET_MIN, default 345 - a GitHub job may run 6 h; quant/engine_job.sh queues the next job).
#  z169: (1) no Alpaca keys -> stop at once with a clear error instead of sitting blind for six hours;
#  (2) started early (or after the close on a weeknight) it waits for 0920 ET of the next session inside its
#  budget, or sleeps to the end of the job and exits 3 = "queue the next job" - so the engine no longer depends
#  on GitHub starting the 0920 schedule (it created few scheduled runs on 10-26..10-30). Gaps over 20 h
#  (weekends, holidays) exit 0: the heartbeat or the schedule starts Monday.
#  z323: a live trading address or a live key stops the job here, before it waits, reads or trades (quant/paper_only.py).
#  Exit codes: 0 done · 2 not configured, or not the paper account · 3 bridging - queue the next job.
# ============================================================
import asyncio
import os
import sys
import time
from datetime import datetime, timedelta, timezone

from . import market_hours as mh, paper_only
from .config import CFG

LEAD_MIN = 10                       # start 10 minutes before the open
BRIDGE_MAX_H = float(os.environ.get("QUANT_BRIDGE_MAX_H", "20"))   # a weeknight is 1600 -> 0920 = 17.3 h; a weekend 65 h


def seconds_to_start(now_utc=None):
    """0 if the engine should run now (a trading day, between 0920 ET and the close), else seconds until 0920 ET
    of the next session."""
    now_utc = now_utc or datetime.now(timezone.utc)
    et = mh.et_now(now_utc)
    ok, close, _ = mh.day_status(et.date())
    m = et.hour * 60 + et.minute
    if ok and mh.OPEN_MIN - LEAD_MIN <= m < close:
        return 0
    if ok and m < mh.OPEN_MIN - LEAD_MIN:
        start = et.replace(hour=9, minute=30, second=0, microsecond=0) - timedelta(minutes=LEAD_MIN)
    else:
        nxt = mh.next_open(et)
        if nxt is None:
            return None
        start = nxt - timedelta(minutes=LEAD_MIN)
    return max(0, int((start - et).total_seconds()))


def main():
    if not (os.environ.get("ALPACA_KEY_ID", "").strip() and os.environ.get("ALPACA_SECRET_KEY", "").strip()):
        print("::error::ALPACA_KEY_ID / ALPACA_SECRET_KEY are not set in TRAPP2-QUANT's Actions secrets - the engine has "
              "no market data and no paper account. Add them (the same paper keys as the books) and re-run.", flush=True)
        return 2
    if CFG.execution != "sim":                          # z323: the broker checks again on every request
        why = paper_only.why_not(CFG.alpaca_trading.rstrip("/"), os.environ["ALPACA_KEY_ID"])
        if why:
            print(f"::error::PAPER LOCK: the engine did not start - {why}. This book trades Alpaca's paper account only, and no "
                  "setting changes that (quant/paper_only.py). Use the paper account's keys and delete QUANT_ALPACA_TRADING.", flush=True)
            return 2
    budget = float(os.environ.get("QUANT_BUDGET_MIN", "345")) * 60
    t0 = time.time()
    wait = seconds_to_start()
    if wait is None:
        print("[run] no session found in the next 20 days", flush=True)
        return 0
    if wait > 0:
        if wait > BRIDGE_MAX_H * 3600:
            print(f"[run] {mh.session_now()['text']} - the next session is {wait / 3600:.1f} h away (weekend / holiday): not waiting", flush=True)
            return 0
        if wait <= budget - 15 * 60:
            print(f"[run] {mh.session_now()['text']} - waiting {wait // 60} min for 0920 ET", flush=True)
            time.sleep(wait)
        else:
            nap = max(0, budget - 5 * 60)
            print(f"[run] {mh.session_now()['text']} - 0920 ET is {wait / 3600:.1f} h away: sleeping {nap / 3600:.1f} h, then the next job takes over", flush=True)
            time.sleep(nap)
            return 3
    from .engine import Engine
    from .feed import FeedManager
    from .universe import build, load
    uni = load()
    if str(uni.get("asOf", ""))[:10] != mh.et_now().date().isoformat():
        uni = build()
    from .macro import current_quads, regime_gate
    uni["quad"] = current_quads()                       # z177: official + nowcast quad on every trade
    q = uni["quad"]
    print(f"[run] macro quad: official Q{q.get('official')} (as of {q.get('officialAsOf')}) · market nowcast Q{q.get('nowcast')} "
          f"(as of {q.get('nowcastAsOf')})" + (f" · {q['note']}" if q.get("note") else ""), flush=True)
    uni["regime"] = regime_gate(q)                      # z180: quad-split approvals trade live only through this gate
    rg = uni["regime"]
    print(f"[run] regime gate: {'OPEN' if rg['ok'] else 'SHUT'} - {rg['why']} · quad-split approvals "
          f"{'may trade live' if rg['ok'] else 'stay in shadow'}", flush=True)
    from . import tape                                  # z202: the market tape - the read as known at the open + SPY's prior close
    try:
        uni["mkt"] = tape.current(mh.et_now().date())
    except Exception as e:
        uni["mkt"] = {}
        print(f"[run] market tape unavailable ({type(e).__name__}: {e}) - trades carry no mkt / spx tags", flush=True)
    print(f"[run] {tape.describe(uni['mkt'])}", flush=True)
    from . import signals as qsig                       # z217: the quant signal library's events from the last session
    try:
        uni["events"] = qsig.load_events(mh.et_now().date())
    except Exception as e:
        uni["events"] = {"events": [], "why": f"{type(e).__name__}: {e}"}
    print(f"[run] {qsig.describe(uni['events'])}", flush=True)
    eng = Engine(CFG, uni)
    eng.refresh_now = tape.trends_now                   # z202: the live Today's Trends read, refreshed every 30 min
    from .universe import watch_symbols
    watch = watch_symbols(uni, CFG.min_dollar_volume)          # z178: what can trade, plus the reference ETFs
    stream = watch if CFG.feed == "sip" else uni["stream"][:CFG.stream_limit]
    # z178: keep the poll under ~170 requests a minute (Alpaca's free limit is 200): 200 symbols a request
    # z328: on the free plan the stream takes stream_channels // 2 of these (quotes + trades); the poller has the rest
    n_alp = len(stream) if CFG.feed == "sip" else min(len(stream), max(1, CFG.stream_channels // 2))
    n_req = -(-max(0, len(watch) - n_alp) // 200)
    poll_every = max(CFG.poll_seconds, -(-n_req * 60 // 170)) if n_req else CFG.poll_seconds
    from dataclasses import replace as _dc_replace
    feeds = FeedManager(eng.book, watch, stream, _dc_replace(CFG, poll_seconds=poll_every))
    print(f"[run] watching {len(watch)} of {len(uni['symbols'])} symbols (the rest are below ${CFG.min_dollar_volume / 1e6:.0f}M a day) · "
          f"poll every {poll_every} s ({n_req} requests)", flush=True)
    live = [n for n in CFG.strategies if eng.live_for(n)]
    from .config import FEED_FROM
    print(f"[run] {len(uni['symbols'])} symbols ({n_alp} streamed by Alpaca{f' of {len(stream)}' if n_alp < len(stream) else ''}, feed {CFG.feed} from {FEED_FROM}) · live: {', '.join(live) or 'none'} · "
          f"shadow: {', '.join(n for n in CFG.strategies if n not in live) or 'none'} · execution {CFG.execution}"
          f" · Supabase {'on' if os.environ.get('SUPABASE_URL') and os.environ.get('SUPABASE_SERVICE_ROLE') else 'OFF (GitHub only)'}", flush=True)
    left = budget - (time.time() - t0)
    summ = asyncio.run(eng.run(until_epoch=time.time() + left, feeds=feeds))
    lv = summ.get("live") or {}
    print(f"[run] done · trades today {len(eng.ledger.closed)} · day P&L ${eng.ledger.pnl:+.2f} · live overall n {lv.get('n')} win {lv.get('winRate')} "
          f"exp {lv.get('expectancyBps')} bps · counts {dict(eng.counts)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
