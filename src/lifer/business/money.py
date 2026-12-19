"""Exact arithmetic for money, quantities, prices and taxes. No floats anywhere.

    money      whole units of the currency's smallest part (cents, millimes, yen)
    quantity   thousandths                                  1.5 kg   -> 1500
    price      hundredths of the smallest part, per unit    0.0125 € -> 125
    rate       thousandths of a percent                     19 %     -> 19000
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Iterable, Optional, Sequence, Union

QTY = 1000
PRICE = 100
RATE = 1000
PERCENT = 100 * RATE

# An invisible mark before a sign or a quantity: without it, a right to left text shows "-5" as "5-".
LTR = "\u200e"

# code: (decimals, name). Any other code can be typed; it gets 2 decimals unless the user changes it.
CURRENCIES = {
    "EUR": 2, "USD": 2, "GBP": 2, "CHF": 2, "CAD": 2, "TND": 3, "DZD": 2, "MAD": 2, "LYD": 3, "EGP": 2, "MRU": 2,
    "SAR": 2, "AED": 2, "QAR": 2, "KWD": 3, "BHD": 3, "OMR": 3, "JOD": 3, "IQD": 3, "LBP": 2, "TRY": 2, "XOF": 0,
    "XAF": 0, "JPY": 0, "CNY": 2, "INR": 2, "BRL": 2, "AUD": 2,
}


def rnd(x: Union[Fraction, int]) -> int:
    """Nearest whole number; halves go away from zero (as people expect on an invoice)."""
    x = Fraction(x)
    n = (2 * abs(x.numerator) + x.denominator) // (2 * x.denominator)
    return -n if x < 0 else n


def parse(text: Optional[str], scale: int) -> Optional[int]:
    """'1 234,50' -> whole number at `scale`. None when unreadable or when it has more decimals than fit."""
    t = re.sub(r"[\s\u00a0\u202f'’]", "", (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")))
    if "," in t and "." in t:        # the last one is the decimal mark
        t = t.replace("," if t.rfind(".") > t.rfind(",") else ".", "")
    t = t.replace(",", ".")
    if not re.fullmatch(r"[-+]?(\d+(\.\d*)?|\.\d+)", t):
        return None
    v = Fraction(t) * scale
    return int(v) if v.denominator == 1 else None


def plain(value: int, scale: int, keep: int = 0) -> str:
    """The number as typed in a form: no separators, no useless zeros beyond `keep` decimals."""
    digits = len(str(scale)) - 1
    sign, n = "-" if value < 0 else "", abs(value)
    whole, frac = divmod(n, scale)
    f = str(frac).rjust(digits, "0") if digits else ""
    while len(f) > keep and f.endswith("0"):
        f = f[:-1]
    return f"{sign}{whole}" + (f".{f}" if f else "")


@dataclass(frozen=True)
class Currency:
    code: str = "EUR"
    decimals: int = 2

    @property
    def unit(self) -> int:
        return 10 ** self.decimals

    def fmt(self, amount: int, code: bool = True) -> str:
        """'1 234.50 EUR' with a no-break space, so it never wraps."""
        s = plain(abs(amount), self.unit, self.decimals)
        whole, _dot, frac = s.partition(".")
        whole = re.sub(r"(?<=\d)(?=(\d{3})+$)", "\u202f", whole)
        return (LTR + "−" if amount < 0 else "") + whole + (f".{frac}" if frac else "") + (f"\u00a0{self.code}" if code else "")

    def parse(self, text: str) -> Optional[int]:
        return parse(text, self.unit)

    def parse_price(self, text: str) -> Optional[int]:
        return parse(text, self.unit * PRICE)

    def plain(self, amount: int) -> str:
        return plain(amount, self.unit, self.decimals)

    def plain_price(self, price: int) -> str:
        return plain(price, self.unit * PRICE, self.decimals)

    def fmt_price(self, price: int) -> str:
        whole, _dot, frac = self.plain_price(price).lstrip("-").partition(".")
        whole = re.sub(r"(?<=\d)(?=(\d{3})+$)", "\u202f", whole)
        return (LTR + "−" if price < 0 else "") + whole + (f".{frac}" if frac else "")


def fmt_qty(qty: int) -> str:
    return plain(qty, QTY)


def fmt_rate(rate: int) -> str:
    return plain(rate, RATE) + "%"


def amount_of(qty: int, price: int) -> int:
    return rnd(Fraction(qty * price, QTY * PRICE))


# ---------------------------------------------------------------- taxes
@dataclass(frozen=True)
class Tax:
    id: int
    name: str
    rate: int                  # percent x 1000, or money: per unit for kind "fixed", once per document for "document"
    kind: str = "percent"      # percent | fixed | document
    included: bool = False
    compound: bool = False


@dataclass
class Line:
    qty: int
    price: int
    discount: int = 0          # percent x 1000
    taxes: Sequence[Tax] = ()
    net: int = 0
    tax: int = 0
    by_tax: dict = field(default_factory=dict)   # tax id -> amount


@dataclass
class Totals:
    net: int
    tax: int
    total: int
    taxes: list               # (Tax, base, amount) in order of appearance


def _share(exact: list[Fraction]) -> list[int]:
    """Whole numbers close to `exact` whose sum is the rounded sum: the leftover cents go to the largest remainders."""
    target = rnd(sum(exact, Fraction(0)))
    low = [x.numerator // x.denominator for x in exact]
    order = sorted(range(len(exact)), key=lambda i: (low[i] - exact[i], i))
    for i in order[:target - sum(low)]:
        low[i] += 1
    return low


def compute(lines: Iterable[Line]) -> Totals:
    """Fill net and tax of each line and return the document's totals.

    Each tax is rounded once for the whole document and then spread over its lines, so the lines always add up to
    the totals. A tax included in the price never changes what the customer pays.

    A "document" tax (a stamp duty) is charged once per document when any line carries it, and booked on the first
    such line. It is never included in prices and no other tax is charged on it (its base is 0)."""
    lines = list(lines)
    exact: dict[int, list] = {}          # tax id -> [(line index, exact amount, exact base)]
    taxes: dict[int, Tax] = {}
    gross = []
    for n, ln in enumerate(lines):
        g = rnd(Fraction(ln.qty * ln.price, QTY * PRICE) * Fraction(PERCENT - ln.discount, PERCENT))
        gross.append(g)
        ln.by_tax = {}
        for t in ln.taxes:
            if t.kind == "document" and t.id not in exact:
                taxes[t.id] = t
                exact[t.id] = [(n, Fraction(t.rate), Fraction(0))]
        ordered = sorted((t for t in ln.taxes if t.kind != "document"), key=lambda t: not t.included)
        # included first; otherwise keep the order
        # every tax is a*x + b, with x the amount before tax
        parts, sa, sb = [], Fraction(0), Fraction(0)
        ia = ib = Fraction(0)
        for t in ordered:
            if t.kind == "fixed":
                a, b = Fraction(0), Fraction(t.rate * ln.qty, QTY)
            else:
                r = Fraction(t.rate, PERCENT)
                a, b = (r * (1 + sa), r * sb) if t.compound else (r, Fraction(0))
            parts.append((t, a, b, sa if t.compound else Fraction(0), sb if t.compound else Fraction(0)))
            sa, sb = sa + a, sb + b
            if t.included:
                ia, ib = ia + a, ib + b
        x = (g - ib) / (1 + ia)
        for t, a, b, pa, pb in parts:
            taxes.setdefault(t.id, t)
            exact.setdefault(t.id, []).append((n, a * x + b, x * (1 + pa) + pb))
    included = [0] * len(lines)
    summary = []
    for tid, rows in exact.items():
        amounts = _share([a for _n, a, _b in rows])
        for (n, _a, _b), amt in zip(rows, amounts):
            lines[n].by_tax[tid] = lines[n].by_tax.get(tid, 0) + amt
            if taxes[tid].included:
                included[n] += amt
        summary.append((taxes[tid], rnd(sum((b for _n, _a, b in rows), Fraction(0))), sum(amounts)))
    summary.sort(key=lambda s: s[0].kind == "document")   # a stamp duty comes after the other taxes
    for n, ln in enumerate(lines):
        ln.net = gross[n] - included[n]
        ln.tax = sum(ln.by_tax.values())
    net, tax = sum(ln.net for ln in lines), sum(ln.tax for ln in lines)
    return Totals(net, tax, net + tax, summary)
