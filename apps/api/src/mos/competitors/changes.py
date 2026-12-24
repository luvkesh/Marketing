"""Finding prices and changes in code (backlog G.1.2, G.1.3). No model reads competitors.

Prices: an amount after a currency sign or code (₹, Rs, INR, $, USD, €, EUR, £, GBP), kept as
integer minor units (two decimals for these currencies) with the few words before it as its
context, so the same offer is matched across readings. Changes between two readings:
- a price with the same context moved (``price_up``/``price_down``, with the percent),
  appeared (``price_new``) or is gone (``price_gone``);
- the page's lines changed apart from the amounts (``text_changed``, with lines added);
- followers moved by at least 5% (``followers_moved``); posts went up (``new_posts``).
A count the platform did not give is not compared (missing is not zero).
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Any

CURRENCIES = {
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}
PRICE = re.compile(
    r"(?P<cur>₹|\$|€|£|\b(?:rs\.?|inr|usd|eur|gbp))\s?(?P<amount>[0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
WORD = re.compile(r"[a-z0-9]+", re.IGNORECASE)
DIGITS = re.compile(r"[0-9][0-9,.]*")
MAX_PRICES = 50
FOLLOWERS_MOVE = 0.05


@dataclass(frozen=True)
class Found:
    kind: str
    key: str
    summary: str
    detail: dict[str, Any]


def content_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def prices(text: str) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for line in text.splitlines():
        for m in PRICE.finditer(line):
            currency = CURRENCIES[m["cur"].lower()]
            raw = m["amount"].replace(",", "")
            whole, _, frac = raw.partition(".")
            minor = int(whole) * 100 + int((frac + "00")[:2])
            # The words as the page writes them, for people; matched without case.
            words = WORD.findall(line[: m.start()])[-6:]
            context = " ".join(words) or "price"
            key = _key(currency, context)
            if key not in out and len(out) < MAX_PRICES:
                out[key] = {"currency": currency, "amount_minor": minor, "context": context}
    return list(out.values())


def _lines(excerpt: str | None) -> list[str]:
    return [" ".join(x.split()) for x in (excerpt or "").splitlines() if x.strip()]


def _key(currency: str, context: str) -> str:
    return f"{currency}:{context.lower()}"


SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}


def _money(minor: int, currency: str) -> str:
    """As the app shows money (``formatMinor``): ₹1,25,000.00 for rupees (Indian grouping),
    $1,250.00 for the others. Integer arithmetic only."""
    whole, cents = divmod(abs(minor), 100)
    digits = str(whole)
    if currency == "INR" and len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([head, *groups, tail])
    else:
        digits = f"{whole:,}"
    sign = "-" if minor < 0 else ""
    return f"{sign}{SYMBOLS.get(currency, currency + ' ')}{digits}.{cents:02d}"


def _lines_word(n: int) -> str:
    return "1 new line" if n == 1 else f"{n} new lines"


def compare(before: dict[str, Any] | None, after: dict[str, Any]) -> list[Found]:
    """``before`` and ``after`` hold ``prices``, ``counts`` and ``excerpt`` of two readings
    of one watch; the first reading has no ``before`` and gives no change."""
    if before is None:
        return []
    found: list[Found] = []
    old = {_key(p["currency"], p["context"]): p for p in before["prices"]}
    new = {_key(p["currency"], p["context"]): p for p in after["prices"]}
    for key, p in new.items():
        q = old.get(key)
        if q is None:
            found.append(
                Found(
                    "price_new",
                    key,
                    f"New price: {p['context']} {_money(p['amount_minor'], p['currency'])}",
                    {
                        "after": p["amount_minor"],
                        "currency": p["currency"],
                        "context": p["context"],
                    },
                )
            )
        elif q["amount_minor"] != p["amount_minor"]:
            a, b = q["amount_minor"], p["amount_minor"]
            percent = round((b - a) * 100 / a, 1) if a else None
            kind = "price_up" if b > a else "price_down"
            word = "up" if b > a else "down"
            found.append(
                Found(
                    kind,
                    key,
                    f"Price {word}: {p['context']} {_money(a, p['currency'])} → "
                    f"{_money(b, p['currency'])}",
                    {
                        "before": a,
                        "after": b,
                        "currency": p["currency"],
                        "percent": percent,
                        "context": p["context"],
                    },
                )
            )
    for key, q in old.items():
        if key not in new:
            found.append(
                Found(
                    "price_gone",
                    key,
                    f"Price gone: {q['context']} {_money(q['amount_minor'], q['currency'])}",
                    {
                        "before": q["amount_minor"],
                        "currency": q["currency"],
                        "context": q["context"],
                    },
                )
            )
    masked_old = {DIGITS.sub("#", x) for x in _lines(before.get("excerpt"))}
    added = [x for x in _lines(after.get("excerpt")) if DIGITS.sub("#", x) not in masked_old]
    gone = len(masked_old - {DIGITS.sub("#", x) for x in _lines(after.get("excerpt"))})
    if added or gone:
        found.append(
            Found(
                "text_changed",
                "text",
                "Page changed: "
                + ", ".join(
                    ([_lines_word(len(added))] if added else [])
                    + ([f"{gone} gone"] if gone else [])
                ),
                {"added": added[:5], "added_count": len(added), "gone_count": gone},
            )
        )
    oc, nc = before["counts"], after["counts"]
    if "followers_count" in oc and "followers_count" in nc and oc["followers_count"] > 0:
        a, b = oc["followers_count"], nc["followers_count"]
        move = (b - a) / a
        if abs(move) >= FOLLOWERS_MOVE:
            found.append(
                Found(
                    "followers_moved",
                    "followers_count",
                    f"Followers {'up' if b > a else 'down'} {abs(move) * 100:.1f}%: {a:,} → {b:,}",
                    {"before": a, "after": b, "percent": round(move * 100, 1)},
                )
            )
    if "media_count" in oc and "media_count" in nc and nc["media_count"] > oc["media_count"]:
        n = nc["media_count"] - oc["media_count"]
        found.append(
            Found(
                "new_posts",
                "media_count",
                f"{n} new post{'s' if n != 1 else ''}",
                {"before": oc["media_count"], "after": nc["media_count"], "new": n},
            )
        )
    return found
