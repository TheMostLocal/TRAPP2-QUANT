import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from quant.book import Book
from quant.feed import AlpacaStream


class StreamProtocol(unittest.TestCase):
    """A local websocket server speaking Alpaca's market-data protocol: connected -> auth -> subscribe -> data;
    it drops the connection once to prove the client reconnects and re-subscribes."""

    def test_auth_subscribe_data_and_reconnect(self):
        import websockets
        seen = {"auth": 0, "subs": [], "conns": 0}

        async def handler(ws):
            seen["conns"] += 1
            await ws.send(json.dumps([{"T": "success", "msg": "connected"}]))
            a = json.loads(await ws.recv())
            seen["auth"] += a.get("action") == "auth" and a.get("key") == "k"
            await ws.send(json.dumps([{"T": "success", "msg": "authenticated"}]))
            sub = json.loads(await ws.recv())
            seen["subs"].append(sub)
            await ws.send(json.dumps([{"T": "subscription", "quotes": sub["quotes"], "trades": sub["trades"]}]))
            px = 230.0 + seen["conns"]
            await ws.send(json.dumps([{"T": "q", "S": "AAPL", "bp": px, "ap": px + 0.02, "bs": 3, "as": 4, "t": "2026-10-26T14:30:05.123Z"},
                                      {"T": "t", "S": "BRK.B", "p": 480.5, "s": 10, "t": "2026-10-26T14:30:06Z"}]))
            if seen["conns"] == 1:
                await ws.close()                                   # drop the first connection
                return
            await asyncio.sleep(5)

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as srv:
                port = srv.sockets[0].getsockname()[1]
                b = Book()
                s = AlpacaStream(b, ["AAPL", "BRK-B"], "iex", "k", "s", url=f"ws://127.0.0.1:{port}")
                stop = asyncio.Event()
                t = asyncio.create_task(s.run(stop))
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    if seen["conns"] >= 2 and abs((b.get("AAPL").bid or 0) - 232.0) < 1e-9:
                        break
                stop.set()
                await asyncio.wait_for(t, 10)
                return b, s

        b, s = asyncio.run(main())
        self.assertEqual(seen["conns"], 2, "reconnected after the drop")
        self.assertEqual(seen["auth"], 2)
        self.assertEqual(seen["subs"][1], {"action": "subscribe", "quotes": ["AAPL", "BRK.B"], "trades": ["AAPL", "BRK.B"]})
        self.assertAlmostEqual(b.get("AAPL").mid(), 232.01)                # data from the second connection
        self.assertEqual(b.get("BRK-B").last, 480.5)
        self.assertGreaterEqual(s.msgs, 4)


class FreePlanLimit(unittest.TestCase):
    """z328: Alpaca's free plan counts each symbol once per channel (quotes, trades). 30 symbols in both were refused at
    every start of 12-28 ('405 symbol limit exceeded'). The stream asks for channels // 2 symbols, halves on a 405, and
    the names it didn't get go to the poller."""

    def serve(self, limit, refuse_auth=False):
        import websockets
        seen = {"subs": [], "conns": 0}

        async def handler(ws):
            seen["conns"] += 1
            await ws.send(json.dumps([{"T": "success", "msg": "connected"}]))
            await ws.recv()
            if refuse_auth:
                await ws.send(json.dumps([{"T": "error", "code": 406, "msg": "connection limit exceeded"}]))
                return
            await ws.send(json.dumps([{"T": "success", "msg": "authenticated"}]))
            while True:
                sub = json.loads(await ws.recv())
                seen["subs"].append(sub)
                if len(sub["quotes"]) + len(sub["trades"]) > limit:
                    await ws.send(json.dumps([{"T": "error", "code": 405, "msg": "symbol limit exceeded"}]))
                    continue
                await ws.send(json.dumps([{"T": "subscription", "quotes": sub["quotes"], "trades": sub["trades"]}]))
                await ws.send(json.dumps([{"T": "q", "S": sub["quotes"][0], "bp": 10.0, "ap": 10.02, "bs": 1, "as": 1, "t": "2026-12-29T14:30:05Z"}]))
                await asyncio.sleep(5)
                return
        return websockets, handler, seen

    def run_stream(self, limit, symbols, channels):
        websockets, handler, seen = self.serve(limit)

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as srv:
                port = srv.sockets[0].getsockname()[1]
                b = Book()
                s = AlpacaStream(b, symbols, "iex", "k", "s", url=f"ws://127.0.0.1:{port}", channels=channels)
                stop = asyncio.Event()
                t = asyncio.create_task(s.run(stop))
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    if s.connected and s.msgs:
                        break
                live = list(s.live)
                stop.set()
                await asyncio.wait_for(t, 10)
                return b, s, live
        return (*asyncio.run(main()), seen)

    def test_thirty_symbols_fit_thirty_channels(self):
        syms = [f"S{i:02d}" for i in range(30)]
        b, s, live, seen = self.run_stream(limit=30, symbols=syms, channels=30)
        self.assertEqual(len(seen["subs"]), 1, "one subscribe, accepted")
        self.assertEqual(seen["subs"][0]["quotes"], syms[:15])
        self.assertEqual(seen["subs"][0]["trades"], syms[:15])
        self.assertEqual(live, syms[:15])
        self.assertAlmostEqual(b.get("S00").mid(), 10.01)

    def test_a_405_halves_the_request_on_the_same_connection(self):
        syms = [f"S{i:02d}" for i in range(30)]
        b, s, live, seen = self.run_stream(limit=10, symbols=syms, channels=30)
        self.assertEqual([len(x["quotes"]) for x in seen["subs"]], [15, 7, 3])
        self.assertEqual(seen["conns"], 1, "no reconnect for a 405")
        self.assertEqual(live, syms[:3])
        self.assertEqual(s.cap, 3, "kept for the next connection")
        self.assertEqual(s.batch(), syms[:3])

    def test_no_cap_on_the_paid_feed(self):
        syms = [f"S{i:02d}" for i in range(40)]
        s = AlpacaStream(Book(), syms, "sip", "k", "s", channels=None)
        self.assertEqual(s.batch(), syms)

    def test_a_406_waits_out_the_dead_connection(self):
        import contextlib
        import io
        websockets, handler, seen = self.serve(30, refuse_auth=True)
        buf = io.StringIO()

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as srv:
                port = srv.sockets[0].getsockname()[1]
                s = AlpacaStream(Book(), ["AAPL"], "iex", "k", "s", url=f"ws://127.0.0.1:{port}", channels=30)
                t = asyncio.create_task(s.run(asyncio.Event()))
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    if "retry in" in buf.getvalue():
                        break
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await t
        with contextlib.redirect_stdout(buf):
            asyncio.run(main())
        self.assertIn("406", buf.getvalue())
        self.assertIn("retry in 20s", buf.getvalue())

    def test_names_the_stream_did_not_take_are_polled(self):
        from types import SimpleNamespace
        from quant.feed import FeedManager
        os.environ["ALPACA_KEY_ID"], os.environ["ALPACA_SECRET_KEY"] = "k", "s"
        try:
            syms = [f"S{i:02d}" for i in range(40)]
            fm = FeedManager(Book(), syms, syms[:30], SimpleNamespace(feed="iex", stream_channels=30, poll_seconds=4))
        finally:
            del os.environ["ALPACA_KEY_ID"], os.environ["ALPACA_SECRET_KEY"]
        self.assertEqual(fm.stream.channels, 30)
        self.assertEqual(fm.poller.symbols, syms[30:])
        import time as _t
        fm.stream.connected, fm.stream.last_msg, fm.stream.live = True, _t.time(), syms[:15]

        async def one_turn():
            stop = asyncio.Event()
            t = asyncio.create_task(fm.watchdog(stop))
            await asyncio.sleep(0.05)
            stop.set()
            await asyncio.wait_for(t, 10)
        asyncio.run(one_turn())
        self.assertEqual(fm.poller.extra, syms[15:30], "up: the 15 not streamed are polled")
        fm.stream.connected = False
        asyncio.run(one_turn())
        self.assertEqual(fm.poller.extra, syms[:30], "down: every stream name is polled")


if __name__ == "__main__":
    unittest.main()
