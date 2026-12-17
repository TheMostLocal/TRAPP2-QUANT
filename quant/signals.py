# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   quant/signals.py
#  z217 - THE QUANT SIGNAL LIBRARY'S EVENTS for the event_reversal strategy. TRAPP2-ANALYTICS pipeline/signal_lab.py
#  scans every daily history in the books after each session (03:00 UTC, the analytics workflow) and writes
#  data/signals/active.json: the latest session's events - sigma_puke (a 4-5 sigma down day, the "margin-call puke"),
#  sigma_spike, capitulation_volume, rsi2_washout / rsi2_exhaustion, five_down, the VIX and breadth panics on SPY -
#  each with its side, the asset's daily sigma and the library's verdict on that signal (supported / inconclusive /
#  too few / rejected, from a 2006-2026 event study). This module reads the PREVIOUS session's events once at the
#  start of a job; the strategy trades the day-after move intraday (the book is flat by 1555 ET).
#  QUANT_SIGNALS_URL overrides the source; a file more than one session old is ignored (no stale events traded).
# ============================================================
import json
import os
import urllib.request
from datetime import date, timedelta

from . import market_hours as mh

RAW = "https://raw.githubusercontent.com/TheMostLocal"
URL = os.environ.get("QUANT_SIGNALS_URL") or f"{RAW}/TRAPP2-ANALYTICS/main/data/signals/active.json"
ARCHIVE = os.environ.get("QUANT_SIGNALS_ARCHIVE") or f"{RAW}/TRAPP2-ANALYTICS/main/data/signals/events"
# the signals whose edge, if any, is in the next few sessions - the day after is the first of them
NEXT_DAY = {"sigma_puke", "sigma_spike", "capitulation_volume", "climax_top", "rsi2_washout", "rsi2_exhaustion",
            "five_down", "stretch_below", "stretch_above", "vix_spike", "vix_term_inversion", "panic_breadth"}


def _fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "valuatio-quant"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def prev_session(d):
    """The last NYSE session before d."""
    x = d - timedelta(days=1)
    for _ in range(10):
        if mh.day_status(x)[0]:
            return x
        x -= timedelta(days=1)
    return x


def usable(events, sess):
    """The events of session `sess` the strategy can trade: the next-day signals, US symbols, a buy or a sell."""
    from .universe import us_symbol
    out = []
    for e in events or []:
        if not isinstance(e, dict) or str(e.get("d")) != sess or e.get("s") not in NEXT_DAY:
            continue
        t = str(e.get("t") or "").upper()
        if not us_symbol(t) or e.get("side") not in ("buy", "sell"):
            continue
        out.append(dict(e, t=t))
    return out


def load_archive(days, fetch=None, base=None, log=lambda *a: None):
    """For the lab: {day (date): the usable events of the session before it} from the archive
    (data/signals/events/<session>.json - written each night by the signal lab, the first 90 sessions backfilled).
    A day whose previous session has no file gets nothing. Never raises."""
    f = fetch or _fetch
    b = base or ARCHIVE
    try:
        idx = f(f"{b}/index.json")
        have = set(str(x)[:10] for x in (idx.get("sessions") or [])) if isinstance(idx, dict) else set()
    except Exception as e:                        # noqa: BLE001
        log(f"signal archive unreadable ({type(e).__name__}: {e}) - event_reversal has no events to replay")
        return {}
    out, missing = {}, 0
    for d in days:
        prev = prev_session(d).isoformat()
        if prev not in have:
            missing += 1
            continue
        try:
            doc = f(f"{b}/{prev}.json")
        except Exception:                          # noqa: BLE001
            missing += 1
            continue
        evs = usable((doc or {}).get("events") if isinstance(doc, dict) else None, prev)
        if evs:
            out[d] = evs
    log(f"signal archive: events for {len(out)} of {len(days)} lab days ({missing} without a file for the session before)")
    return out


def load_events(today, fetch=None, url=None):
    """-> {"session", "events": [...], "counts", "why"}: the events of the session before `today` (a date), US symbols
    only, the next-day signals only. Never raises."""
    want = prev_session(today)
    out = {"session": None, "want": want.isoformat(), "events": [], "counts": {}, "why": ""}
    try:
        doc = (fetch or _fetch)(url or URL)
    except Exception as e:                        # noqa: BLE001
        out["why"] = f"unreadable ({type(e).__name__}: {e})"
        return out
    if not isinstance(doc, dict):
        out["why"] = "unreadable (not a signal file)"
        return out
    sess = str(doc.get("session") or "")[:10]
    out["session"] = sess
    if sess != want.isoformat():
        out["why"] = f"the file is for {sess or 'no session'}, not {want.isoformat()} - no events traded today"
        return out
    evs = usable(doc.get("events"), sess)
    out["events"] = evs
    c = {}
    for e in evs:
        k = f"{e['s']}:{e.get('verdict')}"
        c[k] = c.get(k, 0) + 1
    out["counts"] = c
    out["why"] = f"{len(evs)} events from {sess}"
    return out


def describe(ev):
    ev = ev or {}
    n = len(ev.get("events") or [])
    sup = sum(1 for e in ev.get("events") or [] if e.get("verdict") == "supported")
    return (f"quant signals: {n} next-day events from {ev.get('session')} ({sup} on supported signals) - event_reversal "
            f"trades them in shadow until the lab approves it" if n else f"quant signals: none today - {ev.get('why') or 'no file'}")
