# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   quant/strategies/__init__.py
#  The strategies the engine can run (config.py QUANT_STRATEGIES picks them). z217: + event_reversal.
# ============================================================
from .base import Signal, Strategy
from .sector_reversion import SectorReversion
from .etf_arb import EtfArb
from .opening_range import OpeningRange
from .event_reversal import EventReversal

ALL = {"sector_reversion": SectorReversion, "etf_arb": EtfArb, "opening_range": OpeningRange, "event_reversal": EventReversal}
