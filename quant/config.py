# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   quant/config.py
#  Every knob of the quant book in one place; environment variables (repo Variables / secrets) override.
# ============================================================
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

# z274 (#23 adapters, chip 2): the Alpaca feed follows the system's one switch - TRAPP2-CORE pipeline/feeds.json, which
# the engine workflow checks out at _core/ (sparse, that one file). Its providers.alpaca.plan "sip" (a paid real-time
# plan, e.g. Algo Trader Plus) -> feed "sip"; anything else -> "iex" (the free plan's real-time exchange). The repo
# Variable QUANT_FEED, when set, still wins (delete it to follow the switch). No file, or one that doesn't parse -> "iex".
CORE_FEEDS = Path(__file__).resolve().parent.parent / "_core" / "pipeline" / "feeds.json"


def feed_setting(env=None, core_file=None):
    """(feed, where it came from): QUANT_FEED > TRAPP2-CORE feeds.json's Alpaca plan > 'iex'."""
    env = os.environ if env is None else env
    v = (env.get("QUANT_FEED") or "").strip().lower()
    if v in ("iex", "sip"):
        return v, "QUANT_FEED"
    try:
        doc = json.loads(Path(core_file or CORE_FEEDS).read_text(encoding="utf-8"))
        plan = str(((doc.get("providers") or {}).get("alpaca") or {}).get("plan") or "").strip().lower()
        return ("sip" if plan == "sip" else "iex"), f"TRAPP2-CORE feeds.json (Alpaca plan {plan or 'free'})"
    except (OSError, ValueError, AttributeError):
        return "iex", "default (no TRAPP2-CORE feeds.json)"


FEED, FEED_FROM = feed_setting()


def _f(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


@dataclass
class Config:
    # ---- market data -----------------------------------------------------------------------------
    feed: str = FEED                                                # "sip" = Alpaca Algo Trader Plus (all exchanges, real time) - z274: see feed_setting
    stream_limit: int = int(_f("QUANT_STREAM_LIMIT", 30))           # free plan: 30 streamed symbols; sip: raise to the universe
    stream_channels: int = int(_f("QUANT_STREAM_CHANNELS", 30))     # z328: Alpaca's free plan - 30 subscriptions in all, a symbol in
                                                                    # quotes and trades counts twice (so 15 streamed); sip: not used
    poll_seconds: float = _f("QUANT_POLL_SECONDS", 4)               # REST snapshots for everything not streamed
    stale_seconds: float = _f("QUANT_STALE_SECONDS", 30)            # a symbol older than this is not traded
    # ---- the book --------------------------------------------------------------------------------
    capital: float = _f("QUANT_CAPITAL", 100000)
    risk_per_trade: float = _f("QUANT_RISK_PER_TRADE", 0.0015)      # loss at the stop, share of capital (0.15 %)
    max_position_pct: float = _f("QUANT_MAX_POSITION_PCT", 0.05)    # one position <= 5 % of capital
    max_gross_pct: float = _f("QUANT_MAX_GROSS_PCT", 1.5)           # gross exposure <= 150 % of capital
    max_positions: int = int(_f("QUANT_MAX_POSITIONS", 25))
    daily_loss_halt_pct: float = _f("QUANT_DAILY_HALT_PCT", 0.015)  # no new entries after -1.5 % on the day
    max_spread_bps: float = _f("QUANT_MAX_SPREAD_BPS", 8)
    # z174: the universe takes EVERY US stock / ETF in the books (no top-120 cap) - liquidity decides what trades
    max_symbols: int = int(_f("QUANT_MAX_SYMBOLS", 5000))
    min_dollar_volume: float = _f("QUANT_MIN_DV", 5e6)              # no new entry below $5M traded a day
    momentum_min_dollar_volume: float = _f("QUANT_MOMENTUM_MIN_DV", 2e7)   # opening-range breakouts: $20M a day
    # z176: after a trade closes, the same strategy waits this long before trading that symbol again. Without it the ETF
    # arbitrage re-entered the same fund within a minute, over and over (811 of 967 trades on 11-02, ~1 minute each).
    cooldown_min: float = _f("QUANT_COOLDOWN_MIN", 15)
    # z176: send EVERY signal to the Alpaca paper account, proven or not (repository variable QUANT_PAPER_ALL = 1).
    # Still paper money - it trades the losing strategies too, but every fill is a real quote, which measures the
    # true spread and slippage. Off by default: then only lab-approved segments go to Alpaca, the rest is shadow.
    paper_all: bool = os.environ.get("QUANT_PAPER_ALL", "") in ("1", "true", "yes")
    min_price: float = _f("QUANT_MIN_PRICE", 5)
    # ---- session, ET minutes from midnight ---------------------------------------------------------
    no_entry_before: int = 9 * 60 + 40          # let the opening auction settle
    no_entry_after: int = 15 * 60 + 40
    flatten_at: int = 15 * 60 + 55              # the intraday book is flat into the close
    # ---- costs (paper realism: every fill pays the half spread plus this) --------------------------
    slippage_bps: float = _f("QUANT_SLIPPAGE_BPS", 1.0)             # per side, beyond the half spread
    fee_bps_sell: float = _f("QUANT_FEE_BPS_SELL", 0.3)             # SEC + FINRA TAF on sales, rounded up
    backtest_half_spread_bps: float = _f("QUANT_BT_HALF_SPREAD_BPS", 2.0)
    # ---- execution -------------------------------------------------------------------------------
    execution: str = os.environ.get("QUANT_EXECUTION", "alpaca")    # "alpaca" (paper API, real quotes) | "sim"
    # z323: read only so that a wrong address stops the book out loud - quant/paper_only.py refuses any other than this one
    alpaca_trading: str = os.environ.get("QUANT_ALPACA_TRADING", "https://paper-api.alpaca.markets")
    # ---- quality gate: a strategy trades live only if its last backtest earned it -----------------
    gate_min_trades: int = int(_f("QUANT_GATE_MIN_TRADES", 200))
    gate_min_tstat: float = _f("QUANT_GATE_MIN_TSTAT", 2.0)
    gate_min_expectancy_bps: float = _f("QUANT_GATE_MIN_EXP_BPS", 0.5)
    # z217: + event_reversal (the quant signal library's events, the day after - in shadow until the lab approves it)
    strategies: tuple = tuple(s.strip() for s in os.environ.get("QUANT_STRATEGIES", "sector_reversion,etf_arb,opening_range,event_reversal").split(",") if s.strip())
    benchmark_win_rate: float = 0.5075          # Medallion's often-quoted hit rate - the bar to clear, with statistics


CFG = Config()
