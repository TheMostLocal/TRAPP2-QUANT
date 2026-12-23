# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   tests/test_feed_switch.py
#  z274 (#23 adapters, chip 2) - QUANT's Alpaca feed follows the system's one switch (TRAPP2-CORE pipeline/feeds.json,
#  checked out at _core/ by the engine workflow) unless the repo Variable QUANT_FEED says otherwise.
# ============================================================
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from quant.config import feed_setting  # noqa: E402


class FeedSwitch(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.core = Path(self.td.name) / "feeds.json"

    def tearDown(self):
        self.td.cleanup()

    def plan(self, p):
        self.core.write_text(json.dumps({"providers": {"alpaca": {"plan": p}}}))

    def test_the_paid_plan_switches_quant_too(self):
        self.plan("sip")
        self.assertEqual(feed_setting(env={}, core_file=self.core), ("sip", "TRAPP2-CORE feeds.json (Alpaca plan sip)"))

    def test_the_free_plan_is_iex(self):
        self.plan("free")
        self.assertEqual(feed_setting(env={}, core_file=self.core)[0], "iex")

    def test_the_repo_variable_still_wins(self):
        self.plan("sip")
        self.assertEqual(feed_setting(env={"QUANT_FEED": "iex"}, core_file=self.core), ("iex", "QUANT_FEED"))
        self.plan("free")
        self.assertEqual(feed_setting(env={"QUANT_FEED": "SIP"}, core_file=self.core), ("sip", "QUANT_FEED"))

    def test_an_empty_variable_follows_the_switch(self):
        self.plan("sip")                                   # the workflow passes '' when the Variable isn't set
        self.assertEqual(feed_setting(env={"QUANT_FEED": ""}, core_file=self.core)[0], "sip")

    def test_no_file_or_a_broken_one_is_iex(self):
        self.assertEqual(feed_setting(env={}, core_file=self.core)[0], "iex")
        self.core.write_text("{broken")
        self.assertEqual(feed_setting(env={}, core_file=self.core)[0], "iex")
        self.core.write_text(json.dumps(["not", "an", "object"]))
        self.assertEqual(feed_setting(env={}, core_file=self.core)[0], "iex")

    def test_the_shipped_core_file_reads_iex(self):
        here = Path(__file__).resolve().parents[2] / "trapp2-core" / "pipeline" / "feeds.json"
        if here.is_file():                                 # only where a TRAPP2-CORE clone sits beside this repo
            self.assertEqual(feed_setting(env={}, core_file=here)[0], "iex")


if __name__ == "__main__":
    unittest.main()
