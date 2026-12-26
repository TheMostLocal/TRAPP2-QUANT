# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-QUANT
#  >>> FILE PATH:   quant/paper_only.py
#  z321 - THE PAPER LOCK. Every request that can send, change or cancel an order goes out through send() below, and
#  send() refuses anything that isn't Alpaca's PAPER account before a byte leaves the machine.
#
#  Why it is written into the code and not into a setting: this book was built to be measured, not to trade money. Its
#  strategies trade by themselves, and at 1555 ET it closes EVERY position in the account it is signed in to - on a
#  real account that would sell holdings the book never bought. A setting, a key or a new computer must not be able to
#  bring that about. So there is no switch here, on purpose: this module reads no environment variable, repo Variable,
#  secret, file or command-line flag. If the book should ever trade real money, that is Collin's decision, made by
#  changing this file and its tests in a pull request he merges - never by a setting.
#
#  The two signs of a real account:
#    1. the address - Alpaca's own security boundary. Paper is https://paper-api.alpaca.markets, live is
#       https://api.alpaca.markets, and the keys of one are rejected (HTTP 401) by the other. Only the exact paper
#       address passes; everything else, also an address nobody has seen before, is refused.
#    2. the key - live key IDs usually start with "AK", paper ones with "PK". Alpaca calls the prefix a hint, not a
#       guarantee, so a live-looking key is refused, and a key with neither prefix still has to get past the address.
#  Redirects are refused too: Python would carry the keys to wherever the answer points.
#  Alpaca, read 2026-12-26: docs.alpaca.markets/us/docs/authentication · /us/docs/paper-trading ·
#  alpaca.markets/learn/api-key-security-best-practices-for-alpaca-builders
#
#  Not covered: the market data requests (feed.py, backtest.py, lab.py -> data.alpaca.markets), which can't trade.
# ============================================================
import urllib.parse
import urllib.request

PAPER = "https://paper-api.alpaca.markets"
LIVE_KEY_PREFIX = "AK"


class NotPaper(RuntimeError):
    """An order request that wasn't for the paper account. Nothing was sent."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                                  # urllib then raises the 3xx as an HTTPError


def _shown(address):
    """The address for the log: scheme and host only - never a user name, password or key pasted into it."""
    try:
        u = urllib.parse.urlsplit(str(address))
        return f"{u.scheme}://{u.hostname}" if u.scheme and u.hostname else "no readable address"
    except ValueError:
        return "no readable address"


def why_not(address, key):
    """None when the address and the key are the paper account's, else the reason in words (safe to log)."""
    if address != PAPER:
        shown = _shown(address)
        if shown == PAPER:
            return f"the trading address has something added to it - it has to be exactly {PAPER}"
        return f"the trading address is {shown}, not {PAPER}"
    if str(key or "").strip().upper().startswith(LIVE_KEY_PREFIX):
        return f"the API key looks like a real account's (it starts with {LIVE_KEY_PREFIX}; paper keys start with PK)"
    return None


def refuse_unless_paper(address, key):
    why = why_not(address, key)
    if why:
        raise NotPaper(f"PAPER LOCK: refused, nothing was sent - {why}. This book trades Alpaca's paper account only, "
                       "and no setting changes that (quant/paper_only.py)")


def opener(*handlers):
    return urllib.request.build_opener(_NoRedirect, *handlers)


_OPENER = opener()


def send(req, timeout=15):
    """The only way out for an order request. The check reads the request itself, right before it goes - the scheme and
    host urllib is about to connect to and the key it carries - not the setting they came from."""
    refuse_unless_paper(f"{req.type}://{req.host}", req.get_header("Apca-api-key-id"))
    return _OPENER.open(req, timeout=timeout)
