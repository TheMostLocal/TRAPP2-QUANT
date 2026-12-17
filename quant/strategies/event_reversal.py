# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   quant/strategies/event_reversal.py
#  z217 - EVENT REVERSAL (the quant signal library, intraday). Yesterday's close fired a daily event in the library
#  (TRAPP2-ANALYTICS pipeline/signal_lab.py -> quant/signals.py): a 4-5 sigma down day ("margin-call puke"), a
#  blow-off up day, a selling climax, an RSI(2) washout in an uptrend ... Each says which way the next sessions
#  should lean. This book is flat every night, so it captures the FIRST of them: enter between 0945 and 1030 ET (after
#  the opening auction's noise) in the event's direction, stop 1.5 daily sigmas, target 1 sigma, flat at 1555 ET. One
#  trade per symbol per day. Every trade carries the signal ("sig", a segment: the lab approves signal by signal) and its
#  library verdict (recorded) in its tags. It runs in shadow until quant/lab.py approves a variant in a segment - the lab
#  replays the same rule on the last 60 sessions' 1-minute bars with the archived events of each day before
#  (TRAPP2-ANALYTICS data/signals/events/).
# ============================================================
from .base import Signal, Strategy, round_trip_cost_bps
from ..segments import tags_for


class EventReversal(Strategy):
    name = "event_reversal"
    horizon = "intraday"
    DEFAULTS = {"entry_min": 9 * 60 + 45, "last_entry": 10 * 60 + 30, "stop_sigma": 1.5, "target_sigma": 1.0,
                "min_stop_bps": 40.0, "max_stop_bps": 500.0, "cost_mult": 2.0, "supported_only": 0}

    def on_minute(self, book, ctx):
        evs = getattr(ctx, "events", None) or []
        if not evs or not (self.p["entry_min"] <= ctx.minute <= self.p["last_entry"]):
            return []
        done = ctx.traded_today.get(self.name, set())
        out, seen = [], set()
        for e in evs:
            sym = e.get("t")
            if not sym or sym in seen or sym in ctx.open_symbols or sym in done:
                continue
            if self.p["supported_only"] and e.get("verdict") != "supported":
                continue
            st = book.s.get(sym)
            if not st or not st.bars:
                continue
            v = e.get("v") or {}
            sig = v.get("sigma")
            try:
                sig_bps = float(sig) * 1e4
            except (TypeError, ValueError):
                continue
            if not sig_bps > 0:
                continue
            stop = min(self.p["max_stop_bps"], max(self.p["min_stop_bps"], self.p["stop_sigma"] * sig_bps))
            target = self.p["target_sigma"] * sig_bps
            cost = round_trip_cost_bps(st, ctx.cfg)
            if target < self.p["cost_mult"] * cost:
                continue
            side = "long" if e.get("side") == "buy" else "short"
            tags = tags_for(sym, side, ctx)
            tags.update({"sig": e.get("s"), "verdict": e.get("verdict")})         # sig: a segment (z217) · verdict: recorded
            z = v.get("z")
            seen.add(sym)
            out.append(Signal(sym, side, self.name, round(stop, 2), round(target, 2), max(1, ctx.cfg.flatten_at - ctx.minute),
                              score=abs(float(z)) if isinstance(z, (int, float)) else 1.0,
                              reason=f"{e.get('s')} on {e.get('d')} ({e.get('verdict')}) - the day after",
                              meta={"signal": e.get("s"), "eventDate": e.get("d"), "verdict": e.get("verdict"), "sigmaBps": round(sig_bps, 1)},
                              variant=self.variant, tags=tags))
        return out
