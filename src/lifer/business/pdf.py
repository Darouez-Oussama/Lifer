"""PDF documents: quotes, invoices, credit notes, orders and payslips, in the language in use (Arabic right to left)."""
from __future__ import annotations

import base64
import io
import json
from datetime import date
from pathlib import Path
from typing import Optional

from .. import i18n
from ..db import Database, s2d
from ..i18n import _, dt
from . import core, docs, money
from .arabic import ARABIC, shape, visual

FONTS = Path(__file__).resolve().parent / "fonts"
W, H, MARGIN, BOTTOM = 210, 297, 16, 24
INK, GREY, LINE, ACCENT = (28, 32, 40), (110, 118, 132), (222, 226, 233), (58, 108, 244)


class Sheet:
    """A4 pages with text boxes. Positions are given for left to right; right to left mirrors them."""

    def __init__(self, title: str):
        from fpdf import FPDF
        self.rtl = i18n.is_rtl()
        self.foot = ""
        sheet = self

        class Doc(FPDF):
            def footer(self):
                sheet._footer()
        self.pdf = Doc(format="A4")
        self.pdf.set_auto_page_break(False)
        self.pdf.set_title(title)
        self.pdf.set_creator("Lifer")
        self.pdf.add_font("inter", "", FONTS / "Inter-Regular.ttf")
        self.pdf.add_font("inter", "B", FONTS / "Inter-Bold.ttf")
        self.pdf.add_font("arabic", "", FONTS / "Arabic.ttf")
        self._has = {f: set(self.pdf.fonts[f].cmap) for f in ("inter", "arabic")}
        self.pdf.add_page()
        self.y = MARGIN

    # ---- text -----------------------------------------------------------
    def _runs(self, text: str, size: float, bold: bool) -> list[tuple[str, str, str]]:
        """(font, style, text) pieces: Arabic letters come from the Arabic font, everything else from Inter."""
        out: list[tuple[str, str, str]] = []
        for ch in text:
            font = "arabic" if ARABIC.match(ch) else "inter"
            if ord(ch) not in self._has[font]:
                ch, font = "?", "inter"
            if out and out[-1][0] == font:
                out[-1] = (font, out[-1][1], out[-1][2] + ch)
            else:
                out.append((font, "B" if bold and font == "inter" else "", ch))
        return out

    def width(self, text: str, size: float, bold: bool = False) -> float:
        w = 0.0
        for font, style, part in self._runs(text, size, bold):
            self.pdf.set_font(font, style, size)
            w += self.pdf.get_string_width(part)
        return w

    def wrap(self, text: str, w: float, size: float, bold: bool = False) -> list[str]:
        out = []
        for para in shape(text).split("\n"):
            cur = ""
            for word in para.split(" "):
                trial = f"{cur} {word}" if cur else word
                if self.width(trial, size, bold) <= w:
                    cur = trial
                    continue
                if cur:
                    out.append(cur)
                while self.width(word, size, bold) > w and len(word) > 1:  # one very long word: cut it
                    n = len(word)
                    while n > 1 and self.width(word[:n], size, bold) > w:
                        n -= 1
                    out.append(word[:n])
                    word = word[n:]
                cur = word
            out.append(cur)
        return out

    def text(self, x: float, y: float, w: float, text: str, size: float = 9.5, bold: bool = False, color=INK,
             end: bool = False, number: bool = False) -> float:
        """Draw text in a box; returns its height. `end`: against the far side. `number`: never reordered."""
        text = text.replace(money.LTR, "")          # a mark for the screen; the fonts have no glyph for it
        lh = size * 0.3528 * 1.45
        rows = [text] if number else self.wrap(text, w, size, bold)
        if self.rtl:
            x = W - x - w
        right = end != self.rtl
        self.pdf.set_text_color(*color)
        for i, row in enumerate(rows):
            # a line without Arabic (an address, a phone number) keeps its own order in a right to left document
            s = row if number else visual(row, self.rtl and bool(ARABIC.search(row)))
            px = x + w - self.width(s, size, bold) if right else x
            for font, style, part in self._runs(s, size, bold):
                self.pdf.set_font(font, style, size)
                self.pdf.text(px, y + i * lh + lh * 0.75, part)
                px += self.pdf.get_string_width(part)
        return lh * len(rows)

    def rule(self, y: float, x: float = MARGIN, w: float = W - 2 * MARGIN, color=LINE, width: float = 0.25) -> None:
        self.pdf.set_draw_color(*color)
        self.pdf.set_line_width(width)
        x = W - x - w if self.rtl else x
        self.pdf.line(x, y, x + w, y)

    def image(self, data: bytes, x: float, y: float, w: float, h: float) -> None:
        self.pdf.image(io.BytesIO(data), W - x - w if self.rtl else x, y, w, h, keep_aspect_ratio=True)

    def room(self, h: float) -> bool:
        """Start a new page when `h` does not fit. Returns True if it did."""
        if self.y + h <= H - BOTTOM:
            return False
        self.pdf.add_page()
        self.y = MARGIN
        return True

    def _footer(self) -> None:
        self.rule(H - 18)
        self.text(MARGIN, H - 16, 140, self.foot, 7.5, color=GREY)
        self.text(W - MARGIN - 30, H - 16, 30, f"{self.pdf.page_no()}", 7.5, color=GREY, end=True, number=True)

    # ---- tables ---------------------------------------------------------
    def table(self, heads: list[str], widths: list[float], rows: list[list[str]], size: float = 9) -> None:
        """The first column is text, the others are numbers against the far side."""
        def head():
            x = MARGIN
            h = 0.0
            for i, (t, w) in enumerate(zip(heads, widths)):
                h = max(h, self.text(x, self.y, w - 2, t, 8, True, GREY, end=i > 0))
                x += w
            self.y += h + 1.5
            self.rule(self.y, color=GREY, width=0.3)
            self.y += 2
        self.room(30)
        head()
        lh = size * 0.3528 * 1.45
        for r in rows:
            need = lh * len(self.wrap(r[0], widths[0] - 2, size))
            if self.room(min(need, 200) + 4):
                head()
            h, x = self.text(MARGIN, self.y, widths[0] - 2, r[0], size), MARGIN + widths[0]
            for t, w in zip(r[1:], widths[1:]):
                self.text(x, self.y, w - 2, t, size, end=True, number=not ARABIC.search(t))
                x += w
            self.y += h + 2
            self.rule(self.y)
            self.y += 2

    def sums(self, rows: list[tuple[str, str, bool]]) -> None:
        """Label and amount pairs on the far side; the strong ones stand out."""
        self.room(7 * len(rows) + 4)
        for label, value, strong in rows:
            if strong:
                self.rule(self.y, W - MARGIN - 85, 85, GREY, 0.3)
                self.y += 1.5
            size = 11 if strong else 9.5
            self.text(W - MARGIN - 85, self.y, 45, label, size, strong, INK if strong else GREY)
            self.text(W - MARGIN - 42, self.y, 40, value, size, strong, end=True, number=True)
            self.y += 7

    def bytes(self) -> bytes:
        return bytes(self.pdf.output())


def _company(db: Database, sh: Sheet) -> None:
    logo = core.get(db, "biz_logo")
    x = MARGIN
    if logo:
        try:
            sh.image(base64.b64decode(logo), MARGIN, sh.y, 28, 18)
            x += 33
        except Exception:  # noqa: BLE001  (an unreadable picture must not stop the invoice)
            pass
    h = sh.text(x, sh.y, 85, core.get(db, "biz_name") or "—", 13, True)
    info = [core.get(db, "biz_address"), " · ".join(v for v in (core.get(db, "biz_phone"), core.get(db, "biz_email")) if v)]
    if core.get(db, "biz_tax_no"):
        info.append(_("Tax number: {0}", core.get(db, "biz_tax_no")))
    body = "\n".join(v for v in info if v)
    if body:
        h += 1 + sh.text(x, sh.y + h + 1, 85, body, 8.5, color=GREY)
    sh.head_bottom = sh.y + max(h, 20 if logo else 0)


def _day(d: Optional[str]) -> str:
    return dt(s2d(d), "%b %d, %Y")


def file_name(d) -> str:
    name = d["number"] or f"{d['kind']}-draft-{d['id'] % 10000}"
    return "".join(c if c.isalnum() or c in "-_." else "-" for c in name) + ".pdf"


def document(db: Database, doc_id: int) -> bytes:
    d = docs.doc(db, doc_id)
    cur = core.currency(db)
    sh = Sheet(docs.title(d))
    _company(db, sh)
    col = W - MARGIN - 65
    y = sh.y + sh.text(col, sh.y, 65, _(docs.KIND_NAMES[d["kind"]]), 17, True, ACCENT, end=True) + 1
    if d["number"]:
        y += sh.text(col, y, 65, d["number"], 11, True, end=True, number=True) + 1
    else:
        y += sh.text(col, y, 65, _("Draft"), 11, True, (200, 60, 60), end=True) + 1
    facts = [_("Date: {0}", _day(d["date"]))]
    if d["due_date"] and d["kind"] in (docs.INVOICE, docs.BILL):
        facts.append(_("Due: {0}", _day(d["due_date"])))
    elif d["due_date"]:
        facts.append(_("Valid until: {0}", _day(d["due_date"])))
    if d["ref"]:
        facts.append(_("Reference: {0}", d["ref"]))
    if d["source_id"]:
        src = docs.doc(db, d["source_id"])
        if src and src["number"]:
            facts.append(_("For: {0}", src["number"]))
    y += sh.text(col, y, 65, "\n".join(facts), 9, color=GREY, end=True)
    sh.y = max(sh.head_bottom, y) + 10

    con = json.loads(d["contact"] or "{}") or dict(core.contact(db, d["contact_id"]) or {})
    if con.get("name"):
        sh.y += sh.text(MARGIN, sh.y, 90, _("Supplier") if d["kind"] in docs.BUY_KINDS else _("Customer"), 8, True, GREY) + 0.5
        sh.y += sh.text(MARGIN, sh.y, 90, con["name"], 11, True) + 0.5
        more = [con.get("address"), con.get("phone"), con.get("email"),
                _("Tax number: {0}", con["tax_no"]) if con.get("tax_no") else ""]
        sh.y += sh.text(MARGIN, sh.y, 90, "\n".join(v for v in more if v), 8.5, color=GREY)
    sh.y += 8

    tx = core.tax_map(db)
    rows, any_discount = [], any(r["discount"] for r in docs.lines(db, doc_id))
    for r in docs.lines(db, doc_id):
        rate = " + ".join(money.fmt_rate(tx[i].rate) if tx[i].kind == "percent" else tx[i].name
                          for i in core.ids(r["tax_ids"]) if i in tx and tx[i].kind != "document")
        rows.append([r["description"], f"{money.fmt_qty(r['qty'])} {r['unit']}".strip(), cur.fmt_price(r["price"])]
                    + ([money.fmt_rate(r["discount"]) if r["discount"] else ""] if any_discount else [])
                    + [rate, cur.fmt(r["net"], False)])
    heads = [_("Description"), _("Quantity"), _("Price")] + ([_("Discount")] if any_discount else []) + [
        _("Tax"), _("Net amount")]
    sh.table(heads, [66, 24, 26, 18, 20, 24] if any_discount else [78, 26, 28, 20, 26], rows)
    sh.y += 3
    sums = [(_("Net"), cur.fmt(d["net"]), False)]
    if d["status"] != docs.DRAFT:
        sums += [(t["name"], cur.fmt(t["amount"]), False) for t in docs.doc_taxes(db, doc_id)]
    elif d["tax"]:
        sums.append((_("Tax"), cur.fmt(d["tax"]), False))
    sums.append((_("Total"), cur.fmt(d["total"]), True))
    if d["kind"] == docs.INVOICE and d["balance"] is not None and d["balance"] != d["total"]:
        sums += [(_("Paid"), cur.fmt(d["balance"] - d["total"]), False), (_("Left to pay"), cur.fmt(d["balance"]), True)]
    sh.sums(sums)
    foot = core.get(db, "biz_footer") if d["kind"] in docs.SALES_KINDS else ""
    for note in (d["note"], foot):
        if note:
            sh.y += 5
            sh.room(5 * len(sh.wrap(note, W - 2 * MARGIN, 9)))
            sh.y += sh.text(MARGIN, sh.y, W - 2 * MARGIN, note, 9, color=GREY)
    sh.foot = " · ".join(v for v in (core.get(db, "biz_name"), d["number"]) if v)
    return sh.bytes()


def payslip(db: Database, slip_id: int) -> bytes:
    s = db.one("SELECT p.*, r.month, r.date, r.status FROM biz_payslips p JOIN biz_payroll_runs r ON r.id=p.run_id "
               "WHERE p.id=?", (slip_id,))
    cur, who = core.currency(db), json.loads(s["employee"])
    month = dt(date.fromisoformat(s["month"] + "-01"), "%B %Y")
    sh = Sheet(f"{who.get('name', '')} {s['month']}")
    _company(db, sh)
    col = W - MARGIN - 65
    y = sh.y + sh.text(col, sh.y, 65, _("Payslip"), 17, True, ACCENT, end=True) + 1
    y += sh.text(col, y, 65, month, 11, True, end=True) + 1
    if s["status"] != "issued":
        y += sh.text(col, y, 65, _("Draft"), 9, True, (200, 60, 60), end=True)
    sh.y = max(sh.head_bottom, y) + 10
    sh.y += sh.text(MARGIN, sh.y, 90, _("Employee"), 8, True, GREY) + 0.5
    sh.y += sh.text(MARGIN, sh.y, 90, who.get("name", ""), 11, True) + 0.5
    more = [who.get("job"), _("ID number: {0}", who["id_no"]) if who.get("id_no") else ""]
    sh.y += sh.text(MARGIN, sh.y, 90, "\n".join(v for v in more if v), 8.5, color=GREY) + 8
    rows = [[_("Monthly salary"), "", cur.fmt(s["salary"], False)]]
    if s["bonus"]:
        rows.append([_("Bonus"), "", cur.fmt(s["bonus"], False)])
    if s["absence"]:
        rows.append([_("Unpaid leave"), "", cur.fmt(-s["absence"], False)])
    applied = json.loads(s["lines"])
    for r in (x for x in applied if x["side"] == "deduction"):
        rows.append([r["name"], money.fmt_rate(r["rate"]) if r["kind"] == "percent" else "", cur.fmt(-r["amount"], False)])
    sh.table([_("Description"), _("Rate"), _("Amount")], [110, 28, 40], rows)
    sh.y += 3
    sh.sums([(_("Gross pay"), cur.fmt(s["gross"]), False), (_("Deductions"), cur.fmt(-s["deductions"]), False),
             (_("Net pay"), cur.fmt(s["net"]), True)])
    paid = [f"{r['name']}: {cur.fmt(r['amount'])}" for r in applied if r["side"] == "employer"]
    if paid:
        sh.y += 4
        sh.y += sh.text(MARGIN, sh.y, W - 2 * MARGIN, _("Paid on top by the employer") + "\n" + "\n".join(paid), 8.5,
                        color=GREY)
    sh.foot = core.get(db, "biz_name")
    return sh.bytes()
