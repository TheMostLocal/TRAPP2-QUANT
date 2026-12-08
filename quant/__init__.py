"""TRAPP2-QUANT - the intraday / short-horizon quant book (z163). See README.md."""

try:                                   # z211: TRAPP2-1 (disabled on GitHub since 11-24) from the local runner's mirror -
    from . import t21_mirror as _t21   # every quant process (python -m quant.*) imports this package first, so macro.py,
    _t21.install()                     # tape.py and universe.py read TRAPP2-1 through it (quant/t21_mirror.py)
except Exception:                      # the module not committed yet: GitHub only, as before
    _t21 = None
