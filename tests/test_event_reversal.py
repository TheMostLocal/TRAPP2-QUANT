# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   tests/test_event_reversal.py
#  z217 - event_reversal + quant/signals.py: the previous session's events only, US symbols and next-day signals only,
#  the entry window, the side, stop / target from the asset's daily sigma, the cost filter, one trade per symbol, the
#  verdict carried in the tags, supported_only; and a whole simulated session where an event becomes a shadow trade.
#  The lab (quant/lab.py): the archive loader, the day-after candidates, the variant scores, the "sig" segment, and a
#  planted edge in one signal that the lab finds - and only there - and the engine then trades live.
# ============================================================
import os
import shutil
import sys
import tempfile
import unittest
from collections import defaultdict
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from quant import signals as qsig
from quant.book import Book
from quant.config import Config
from quant.strategies import ALL
from quant.strategies.event_reversal import EventReversal


def ev(t, s="sigma_puke", side="buy", d="2026-12-16", verdict="supported", sigma=0.02, z=-4.6):
    return {"t": t, "s": s, "side": side, "d": d, "verdict": verdict, "scope": "equity", "h": 5,
            "v": {"close": 100.0, "z": z, "sigma": sigma}}


def book_with(*syms, px=100.0, half_spread_bps=1.0, t0=1_765_900_000):
    b = Book(list(syms))
    for s in syms:
        for k in range(20):
            b.on_bar(s, t0 + 60 * k, px, px, px, px, 1000, half_spread_bps)
    return b


def ctx(minute, events, cfg=None, open_symbols=(), traded=None):
    return SimpleNamespace(cfg=cfg or Config(), minute=minute, events=events, open_symbols=set(open_symbols),
                           traded_today=traded or defaultdict(set), liquidity={}, sector_etf={}, kinds={}, quad={}, mkt={}, spx_move=None)


class Loader(unittest.TestCase):
    def doc(self, session="2026-12-16", events=None):
        return {"session": session, "events": events if events is not None else [
            ev("AAPL"), ev("GC=F"), ev("MSFT", s="golden_cross"), ev("SPY", s="panic_breadth"), ev("XOM", d="2026-12-15"),
            ev("NVDA", s="sigma_spike", side="sell", verdict="inconclusive")]}

    def test_previous_session_us_symbols_next_day_signals(self):
        out = qsig.load_events(date(2026, 12, 17), fetch=lambda url: self.doc())
        self.assertEqual(out["session"], "2026-12-16")
        self.assertEqual(sorted(e["t"] for e in out["events"]), ["AAPL", "NVDA", "SPY"])   # no futures, no golden cross, no older day
        self.assertEqual(out["counts"], {"sigma_puke:supported": 1, "panic_breadth:supported": 1, "sigma_spike:inconclusive": 1})

    def test_monday_reads_friday_and_a_stale_file_is_ignored(self):
        out = qsig.load_events(date(2026, 12, 21), fetch=lambda url: self.doc(session="2026-12-18", events=[ev("AAPL", d="2026-12-18")]))
        self.assertEqual(len(out["events"]), 1)
        stale = qsig.load_events(date(2026, 12, 17), fetch=lambda url: self.doc(session="2026-12-14"))
        self.assertEqual(stale["events"], [])
        self.assertIn("not 2026-12-16", stale["why"])

    def test_unreadable_never_raises(self):
        def boom(url):
            raise OSError("down")
        out = qsig.load_events(date(2026, 12, 17), fetch=boom)
        self.assertEqual(out["events"], [])
        self.assertIn("unreadable", out["why"])
        self.assertIn("none today", qsig.describe(out))


class Strategy(unittest.TestCase):
    def test_registered_and_in_the_default_list(self):
        self.assertIs(ALL["event_reversal"], EventReversal)
        self.assertIn("event_reversal", Config().strategies)

    def test_window_side_stop_target(self):
        b = book_with("AAPL", "NVDA")
        s = EventReversal()
        evs = [ev("AAPL"), ev("NVDA", s="sigma_spike", side="sell", sigma=0.03, z=5.1)]
        self.assertEqual(s.on_minute(b, ctx(9 * 60 + 40, evs)), [])            # before 0945
        self.assertEqual(s.on_minute(b, ctx(10 * 60 + 31, evs)), [])           # after 1030
        out = {x.symbol: x for x in s.on_minute(b, ctx(9 * 60 + 45, evs))}
        self.assertEqual(out["AAPL"].side, "long")
        self.assertEqual(out["NVDA"].side, "short")
        self.assertEqual(out["AAPL"].stop_bps, 300.0)                         # 1.5 x 200 bps
        self.assertEqual(out["AAPL"].target_bps, 200.0)
        self.assertEqual(out["NVDA"].stop_bps, 450.0)
        self.assertEqual(out["AAPL"].max_hold_min, Config().flatten_at - (9 * 60 + 45))
        self.assertEqual(out["AAPL"].tags["sig"], "sigma_puke")
        self.assertEqual(out["NVDA"].tags["verdict"], "supported")
        self.assertAlmostEqual(out["NVDA"].score, 5.1)

    def test_caps_costs_once_per_symbol_and_supported_only(self):
        b = book_with("AAPL", "KO")
        s = EventReversal()
        out = s.on_minute(b, ctx(600, [ev("AAPL", sigma=0.0003), ev("AAPL", s="rsi2_washout"), ev("AAPL", s="five_down")]))
        self.assertEqual([x.tags["sig"] for x in out], ["rsi2_washout"])     # a 3-bp target < 2 x cost: skipped; one trade per symbol
        out = s.on_minute(b, ctx(600, [ev("AAPL", sigma=0.5)]))
        self.assertEqual(out[0].stop_bps, 500.0)                               # capped
        wide = book_with("KO", half_spread_bps=60)
        self.assertEqual(s.on_minute(wide, ctx(600, [ev("KO")])), [])          # a 120-bp spread eats a 200-bp target
        only = EventReversal(params={"supported_only": 1})
        got = only.on_minute(book_with("AAPL"), ctx(600, [ev("AAPL", verdict="inconclusive")]))
        self.assertEqual(got, [])
        self.assertEqual(s.on_minute(b, ctx(600, [ev("AAPL")], open_symbols=["AAPL"])), [])
        tr = defaultdict(set)
        tr["event_reversal"].add("AAPL")
        self.assertEqual(s.on_minute(b, ctx(600, [ev("AAPL")], traded=tr)), [])


class Session(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_an_event_becomes_a_shadow_trade(self):
        import sim_harness
        from quant.engine import Engine
        base = sim_harness.universe
        try:
            sim_harness.universe = lambda: dict(base(), events={"session": "2026-10-23", "events": [ev("MSFT", d="2026-10-23", sigma=0.02)]})
            eng, _ = sim_harness.run_session(Engine, replace(Config(), execution="sim"), self.d,
                                             gate={"sector_reversion": {"pass": True}, "etf_arb": {"pass": True}, "opening_range": {"pass": True}})
        finally:
            sim_harness.universe = base
        er = [t for t in eng.ledger.closed if t["strategy"] == "event_reversal"]
        self.assertEqual(len(er), 1)
        self.assertEqual(er[0]["symbol"], "MSFT")
        self.assertEqual(er[0]["side"], "long")
        self.assertEqual(er[0]["mode"], "shadow")                              # not approved by the lab
        self.assertGreaterEqual(er[0]["entry_ts"], "2026-10-26T13:45:00+00:00")


# ------------------------------------------------------------------------------------------------ the lab (z217)
import json                                                   # noqa: E402
import math                                                   # noqa: E402
import random                                                 # noqa: E402
from datetime import datetime, timedelta, timezone           # noqa: E402

from quant import lab as LAB                                  # noqa: E402
from quant.segments import keys_for, matches                  # noqa: E402

PUKE = [f"P{i}" for i in range(10)]                           # names whose sigma_puke the next day comes back up
WASH = [f"W{i}" for i in range(10)]                           # names whose rsi2_washout the next day goes nowhere
LUNI = {"symbols": ["XLK"] + PUKE + WASH, "sector_etf": {}, "etf_weights": {}, "momentum": [],
        "liquidity": dict({s: 3e8 for s in PUKE + WASH}, XLK=5e9)}


def lab_session(seed, d, up):
    """1-minute bars for one session: noise everywhere; the names in `up` drift +2 bps a minute from 0945 to 1100."""
    rnd = random.Random(seed)
    t_open = datetime(d.year, d.month, d.day, 13, 30, tzinfo=timezone.utc).timestamp()      # 0930 EDT
    px = {s: 100.0 for s in LUNI["symbols"]}
    bars = {s: [] for s in px}
    for i in range(390):
        for s in px:
            r = rnd.gauss(0, 0.0004) + (0.0002 if (s in up and 15 <= i < 90) else 0.0)
            o = px[s]
            px[s] *= math.exp(r)
            bars[s].append((int(t_open + 60 * i), o, max(o, px[s]), min(o, px[s]), px[s], 1000))
    return bars


def lab_days(n):
    days, d = [], date(2026, 9, 1)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


class LabEvents(unittest.TestCase):
    def test_archive_maps_each_day_to_the_session_before(self):
        files = {"index.json": {"sessions": ["2026-12-14", "2026-12-16", "2026-12-18"]},
                 "2026-12-16.json": {"session": "2026-12-16", "events": [ev("AAPL"), ev("GC=F"), ev("MSFT", s="golden_cross")]},
                 "2026-12-18.json": {"session": "2026-12-18", "events": [ev("NVDA", d="2026-12-18", s="rsi2_washout")]}}
        got = qsig.load_archive([date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 21)], fetch=lambda u: files[u.rsplit("/", 1)[1]], base="x")
        self.assertEqual(sorted(got), [date(2026, 12, 17), date(2026, 12, 21)])         # 12-18 needs 12-17's file: none
        self.assertEqual([e["t"] for e in got[date(2026, 12, 17)]], ["AAPL"])          # US names, next-day signals only
        self.assertEqual(got[date(2026, 12, 21)][0]["s"], "rsi2_washout")              # Monday replays Friday's events

        def boom(u):
            raise OSError("down")
        self.assertEqual(qsig.load_archive([date(2026, 12, 17)], fetch=boom), {})

    def test_candidates_scores_and_the_sig_segment(self):
        d = date(2026, 9, 2)
        evs = [dict(ev(s), d="2026-09-01") for s in PUKE[:2]] + [dict(ev("NOPE"), d="2026-09-01"), dict(ev(PUKE[0], s="five_down"), d="2026-09-01")]
        cand, closes, rets = LAB.session_events(LUNI, lab_session(1, d, set(PUKE)), d, 960, day_events=evs)
        er = [e for e in cand if e["strategy"] == "event_reversal"]
        self.assertEqual(sorted(e["sym"] for e in er), PUKE[:2])                        # one per name, names with bars only
        self.assertTrue(all(e["i"] == 15 and e["tags"]["tod"] == "open" and e["tags"]["sig"] == "sigma_puke" and e["side"] == "long" for e in er))
        sc = [x for x in LAB.score_events(cand, closes, rets, LUNI) if x[0] == "event_reversal"]
        self.assertEqual(len(sc), 2 * len(LAB.GRIDS["event_reversal"]))
        self.assertTrue(all(x[1].startswith("er:") for x in sc))
        self.assertIn("sig:sigma_puke", keys_for(er[0]["tags"]))
        self.assertIn("side:long|sig:sigma_puke", keys_for(er[0]["tags"]))
        self.assertNotIn("sig:", "".join(keys_for({"liq": "mid", "tod": "mid", "side": "long", "sector": "XLK"})))   # others unchanged

    def test_the_lab_finds_the_signal_with_the_edge_and_the_engine_trades_it(self):
        days = lab_days(45)
        cut = 30
        acc = {}
        for k, d in enumerate(days):
            prev = days[k - 1].isoformat() if k else "2026-08-31"
            evs = [dict(ev(s), d=prev) for s in PUKE] + [dict(ev(s, s="rsi2_washout", z=None), d=prev) for s in WASH]
            cand, closes, rets = LAB.session_events(LUNI, lab_session(100 + k, d, set(PUKE)), d, 960, day_events=evs)
            for st, vid, net, tags in LAB.score_events(cand, closes, rets, LUNI):
                for seg in keys_for(tags):
                    acc.setdefault((st, vid, seg, "train" if k < cut else "test"), LAB.Acc()).add(net, d.isoformat())
        m = LAB.build_models(acc, ["event_reversal"], [d.isoformat() for d in days[:cut]], [d.isoformat() for d in days[cut:]])
        live = m["strategies"]["event_reversal"]["live"]
        self.assertTrue(live, [(c["segment"], c["reasons"]) for c in m["strategies"]["event_reversal"]["report"][:5]])
        self.assertTrue(all("sig:rsi2_washout" not in a["segment"] for a in live))
        self.assertTrue(any("sig:sigma_puke" in a["segment"] for a in live))
        # the engine: the approved variant runs, live in its segment only
        a = next(a for a in live if "sig:sigma_puke" in a["segment"])
        dd = tempfile.mkdtemp()
        try:
            with open(os.path.join(dd, "models.json"), "w") as f:
                json.dump({"labVersion": LAB.LAB_VERSION, "strategies": {"event_reversal": {"variants": {a["variant"]: a["params"]}, "live": [{"segment": a["segment"], "variant": a["variant"]}]}}}, f)
            from quant.engine import Engine
            e = Engine(replace(Config(), execution="sim"), dict(LUNI), clock=lambda: 1793026800, data_dir=dd, log=lambda *x: None)
            names = [(s.name, s.variant) for s in e.strategies]
            self.assertIn(("event_reversal", a["variant"]), names)
            from quant.strategies import Signal
            tags_ok = {"liq": "large", "tod": "open", "side": "long", "sector": "none", "kind": "stock", "sig": "sigma_puke"}
            good = Signal(PUKE[0], "long", "event_reversal", 100, 100, 60, variant=a["variant"], tags=tags_ok)
            bad = Signal(WASH[0], "long", "event_reversal", 100, 100, 60, variant=a["variant"], tags=dict(tags_ok, sig="rsi2_washout"))
            self.assertEqual(e.live_signal(good), matches(tags_ok, a["segment"]))
            self.assertFalse(e.live_signal(bad))
        finally:
            shutil.rmtree(dd, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
