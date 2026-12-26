"""z323: the paper lock (quant/paper_only.py). A stand-in plays Alpaca inside urllib and every real connection is
barred, so no test can reach Alpaca - not even the paper account. The keys are made up."""
import contextlib
import email.message
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import urllib.response
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quant.run as R
from quant import paper_only as P
from quant.broker import AlpacaBroker
from quant.config import Config
from quant.engine import Engine
from sim_harness import run_session

ROOT = Path(__file__).resolve().parent.parent
LIVE = "https://api.alpaca.markets"
PAPER_KEY, LIVE_KEY, SECRET = "PKSTANDIN0000000001", "AKSTANDIN0000000001", "stand-in-secret-value"
NOT_PAPER = [
    LIVE, "https://api.alpaca.markets/v2", "https://broker-api.alpaca.markets", "https://data.alpaca.markets",
    "http://paper-api.alpaca.markets",                                   # the right host, not encrypted
    "https://paper-api.alpaca.markets.example.com",                      # look-alikes
    "https://paper-api.alpaca.markets@api.alpaca.markets", "https://api.alpaca.markets#paper-api.alpaca.markets",
    "https://api.alpaca.markets/?x=https://paper-api.alpaca.markets", "https://paper-api.alpaca.markets\\@api.alpaca.markets",
    "https://paper-api.alpaca.markets:8443", "https://paper-api.alpaca.markets/v2", " https://paper-api.alpaca.markets",
    "https://127.0.0.1:9999", "paper-api.alpaca.markets", "paper", "",
]


class StandIn(urllib.request.HTTPSHandler):
    """Alpaca's trading API, played inside urllib: records what would have gone out, fills every order at once."""

    def __init__(self, price=lambda s: 100.0, redirect=None):
        super().__init__()
        self.sent, self.price, self.redirect = [], price, redirect

    def https_open(self, req):
        body = json.loads(req.data.decode()) if req.data else None
        self.sent.append((req.get_method(), req.full_url, req.get_header("Apca-api-key-id"), body))
        h, code, out = email.message.Message(), 200, {}
        if self.redirect:
            h["Location"], code = LIVE + "/v2/orders", self.redirect
        elif body:
            out = {"id": "o1", "status": "filled", "filled_qty": body["qty"], "filled_avg_price": str(self.price(body["symbol"]))}
        r = urllib.response.addinfourl(io.BytesIO(json.dumps(out).encode()), h, req.full_url, code)
        r.msg = "stand-in"
        return r


class Locked(unittest.TestCase):
    def setUp(self):
        def barred(*a, **k):
            raise AssertionError("a test tried to open a real connection")
        for t in (mock.patch.object(socket, "create_connection", barred), mock.patch.object(socket.socket, "connect", barred)):
            t.start()
            self.addCleanup(t.stop)

    def alpaca(self, **k):
        a = StandIn(**k)
        t = mock.patch.object(P, "_OPENER", P.opener(a))
        t.start()
        self.addCleanup(t.stop)
        return a

    def broker(self, address=P.PAPER, key=PAPER_KEY):
        return AlpacaBroker(replace(Config(), execution="alpaca", alpaca_trading=address), key=key, secret=SECRET)

    def every_request(self, br):
        """An order, its look-up, its cancel, and the close-everything at 1555 ET -> (what they answered, the log)."""
        log, raised = io.StringIO(), 0
        with contextlib.redirect_stdout(log):
            out = [br.fill("SPY", "buy", 1, None), br.fill("SPY", "sell", 1, None), br.flatten_all()]
            for method, path in (("GET", "/v2/orders/o1"), ("DELETE", "/v2/orders/o1")):
                try:
                    br._req(method, path)
                except P.NotPaper:
                    raised += 1
        return out, raised, log.getvalue()

    def test_the_paper_account_trades_as_before(self):
        a = self.alpaca()
        for address in (P.PAPER, P.PAPER + "/"):
            a.sent.clear()
            out, raised, log = self.every_request(self.broker(address))
            self.assertEqual((out, raised, log), ([(1, 100.0), (1, 100.0), True], 0, ""))
            self.assertEqual([(m, u) for m, u, _, _ in a.sent], [
                ("POST", "https://paper-api.alpaca.markets/v2/orders"), ("POST", "https://paper-api.alpaca.markets/v2/orders"),
                ("DELETE", "https://paper-api.alpaca.markets/v2/positions?cancel_orders=true"),
                ("GET", "https://paper-api.alpaca.markets/v2/orders/o1"), ("DELETE", "https://paper-api.alpaca.markets/v2/orders/o1")])

    def refused(self, br):
        a = self.alpaca()
        out, raised, log = self.every_request(br)
        self.assertEqual(a.sent, [])                                                # nothing went out
        self.assertEqual((out, raised), ([(0, None), (0, None), False], 2))         # no fill the book could believe in
        self.assertEqual(log.count("PAPER LOCK: refused, nothing was sent"), 3, log)
        self.assertNotIn(br.key, log)
        self.assertNotIn(SECRET, log)
        return log

    def test_every_other_address_is_refused(self):
        for address in NOT_PAPER:
            with self.subTest(address=address):
                self.refused(self.broker(address))
        self.assertIn("the trading address is https://api.alpaca.markets,", self.refused(self.broker(LIVE)))

    def test_a_live_key_is_refused_at_the_paper_address(self):
        for key in (LIVE_KEY, f"  {LIVE_KEY}\n", LIVE_KEY.lower()):
            with self.subTest(key=key):
                self.assertIn("the API key looks like a real account's", self.refused(self.broker(key=key)))

    def test_a_password_in_the_address_stays_out_of_the_log(self):
        for address in (f"https://{LIVE_KEY}:{SECRET}@api.alpaca.markets", f"{LIVE}/?key={LIVE_KEY}", LIVE_KEY):
            with self.subTest(address=address):
                self.assertNotIn("STANDIN", self.refused(self.broker(address)))

    def test_the_check_reads_the_request_not_the_setting(self):
        a = self.alpaca()
        for url, key in ((LIVE + "/v2/orders", PAPER_KEY), (P.PAPER + "/v2/orders", LIVE_KEY), ("http://paper-api.alpaca.markets/v2/orders", PAPER_KEY)):
            with self.subTest(url=url), self.assertRaises(P.NotPaper):
                P.send(urllib.request.Request(url, method="POST", data=b"{}", headers={"APCA-API-KEY-ID": key}))
        proxied = urllib.request.Request(P.PAPER + "/v2/orders", headers={"APCA-API-KEY-ID": PAPER_KEY})
        proxied.set_proxy("api.alpaca.markets", "https")
        with self.assertRaises(P.NotPaper):
            P.send(proxied)
        self.assertEqual(a.sent, [])

    def test_a_redirect_is_not_followed(self):
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                a = self.alpaca(redirect=code)
                br = self.broker()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(br.fill("SPY", "buy", 1, None), (0, None))
                    self.assertFalse(br.flatten_all())
                    with self.assertRaises(urllib.error.HTTPError):
                        br._req("GET", "/v2/orders/o1")
                self.assertEqual({u.split("/v2")[0] for _, u, _, _ in a.sent}, {P.PAPER})
                self.assertEqual(len(a.sent), 3)                                    # one each: nobody went to the live address

    def test_a_session_on_a_live_address_opens_nothing(self):
        until = datetime(2026, 10, 26, 14, 20, tzinfo=timezone.utc)                 # to 1020 ET: past the 0952 breakout
        gate = {n: {"pass": True} for n in ("sector_reversion", "etf_arb", "opening_range")}
        env = {"ALPACA_KEY_ID": PAPER_KEY, "ALPACA_SECRET_KEY": SECRET}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as d:
            a = self.alpaca(price=lambda s: 500.0)
            eng, _ = run_session(Engine, replace(Config(), execution="alpaca", alpaca_trading=P.PAPER), d + "/paper", gate=gate, until_utc=until)
            self.assertGreater(eng.counts["open:live"], 0)                          # the same session does trade on paper
            self.assertGreater(len(a.sent), 0)
            a.sent.clear()
            eng, _ = run_session(Engine, replace(Config(), execution="alpaca", alpaca_trading=LIVE), d + "/live", gate=gate, until_utc=until)
            eng.flatten(eng.clock())
            self.assertEqual((a.sent, eng.positions, eng.counts["open:live"]), ([], [], 0))
            self.assertGreater(eng.counts["fill failed"], 0)


class StartUp(unittest.TestCase):
    """The job stops before it waits, reads or trades; no setting gets past it."""

    def start(self, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("QUANT_", "ALPACA_", "SUPABASE_", "FINNHUB_"))}
        base.update({"ALPACA_KEY_ID": PAPER_KEY, "ALPACA_SECRET_KEY": SECRET, "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}, **env)
        p = subprocess.run([sys.executable, "-m", "quant.run"], cwd=ROOT, env=base, capture_output=True, text=True, timeout=60)
        self.assertNotIn("STANDIN", p.stdout + p.stderr)
        self.assertNotIn(SECRET, p.stdout + p.stderr)
        return p.returncode, p.stdout

    def test_a_live_address_or_key_stops_the_job(self):
        names = set(re.findall(r"QUANT_[A-Z_]+", "".join(f.read_text() for f in (ROOT / "quant").glob("*.py"))))
        everything_on = {n: "1" for n in names | {"QUANT_ALLOW_LIVE", "QUANT_LIVE", "QUANT_PAPER_LOCK"}}
        for env in ({"QUANT_ALPACA_TRADING": LIVE}, {"QUANT_ALPACA_TRADING": ""}, {"ALPACA_KEY_ID": LIVE_KEY},
                    {**everything_on, "QUANT_ALPACA_TRADING": LIVE}, {**everything_on, "QUANT_ALPACA_TRADING": P.PAPER, "ALPACA_KEY_ID": LIVE_KEY}):
            with self.subTest(env=env):
                code, out = self.start(**env)
                self.assertEqual(code, 2, out)
                self.assertIn("::error::PAPER LOCK: the engine did not start", out)

    def test_the_paper_settings_and_the_simulator_still_start(self):
        for cfg, key in ((Config(), PAPER_KEY), (replace(Config(), alpaca_trading=P.PAPER + "/"), PAPER_KEY), (replace(Config(), execution="sim"), LIVE_KEY)):
            with self.subTest(execution=cfg.execution), mock.patch.dict(os.environ, {"ALPACA_KEY_ID": key, "ALPACA_SECRET_KEY": SECRET}), \
                    mock.patch.object(R, "CFG", cfg), mock.patch.object(R, "seconds_to_start", lambda: None), contextlib.redirect_stdout(io.StringIO()) as log:
                self.assertEqual(R.main(), 0)                                       # past the lock, to "no session found"
                self.assertIn("no session found", log.getvalue())


class OneWayOut(unittest.TestCase):
    """New code can't walk around the lock without this going red."""

    def test_only_the_broker_speaks_to_the_trading_api(self):
        trading = re.compile(r"/v[0-9]+/(orders|positions|account)|(?<!data)(?<!stream\.data)\.alpaca\.markets|//api\.alpaca|alpaca[-_]trade[-_]api|alpaca-py|TradingClient")
        files = [f for f in ROOT.rglob("*") if f.suffix in (".py", ".sh", ".yml", ".txt", ".service") and not {"tests", "_core", ".git"} & set(f.relative_to(ROOT).parts)]
        self.assertGreater(len(files), 20)
        found = {f.relative_to(ROOT).as_posix() for f in files if trading.search(f.read_text(encoding="utf-8"))}
        self.assertEqual(found, {"quant/broker.py", "quant/config.py", "quant/paper_only.py"})
        self.assertNotRegex((ROOT / "quant/broker.py").read_text(), r"urlopen|build_opener|http\.client|import requests")

    def test_the_lock_reads_no_setting(self):
        code = re.sub(r"(?m)#.*$", "", (ROOT / "quant/paper_only.py").read_text())
        self.assertNotRegex(code, r"environ|getenv|(?<!\.)\bopen\(|argv|import os|import sys|config")


if __name__ == "__main__":
    unittest.main()
