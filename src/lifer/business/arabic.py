"""Arabic text for PDF: joins the letters and puts mixed text in reading order.

A PDF stores glyphs from left to right and does not shape text by itself. The usual library for that (HarfBuzz) has no
build for Android in Flet's package index, so this does the part Arabic needs: every letter is replaced by its isolated,
initial, medial or final form (Unicode "presentation forms", which the bundled font contains)."""
from __future__ import annotations

import re
import unicodedata

_FORMS: dict[str, dict[str, str]] = {}      # letter -> {"isolated" | "final" | "initial" | "medial": glyph}
_LAM_ALEF: dict[str, dict[str, str]] = {}   # alef that follows lam -> {"isolated" | "final": ligature}
for _cp in range(0xFE80, 0xFEFD):
    _d = unicodedata.decomposition(chr(_cp)).split()
    if len(_d) == 2:
        _FORMS.setdefault(chr(int(_d[1], 16)), {})[_d[0].strip("<>")] = chr(_cp)
    elif len(_d) == 3:
        _LAM_ALEF.setdefault(chr(int(_d[2], 16)), {})[_d[0].strip("<>")] = chr(_cp)
_TATWEEL = "\u0640"
ARABIC = re.compile("[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")


def _mark(ch: str) -> bool:
    return unicodedata.combining(ch) != 0


def _joins_next(ch: str) -> bool:
    return ch == _TATWEEL or "initial" in _FORMS.get(ch, {})


def _joins_prev(ch: str) -> bool:
    return ch == _TATWEEL or "final" in _FORMS.get(ch, {})


def shape(text: str) -> str:
    """Letters replaced by their joined forms, still in logical order. Other text is unchanged."""
    if not ARABIC.search(text):
        return text
    out, prev, i = [], "", 0            # prev: the last letter that is not a vowel mark
    while i < len(text):
        ch = text[i]
        if _mark(ch):
            out.append(ch)
            i += 1
            continue
        joined = bool(prev) and _joins_next(prev) and _joins_prev(ch)
        if ch == "\u0644" and i + 1 < len(text) and text[i + 1] in _LAM_ALEF:
            out.append(_LAM_ALEF[text[i + 1]]["final" if joined else "isolated"])
            prev = text[i + 1]          # an alef never joins the next letter
            i += 2
            continue
        forms = _FORMS.get(ch)
        if forms:
            j = i + 1
            while j < len(text) and _mark(text[j]):
                j += 1
            ahead = j < len(text) and _joins_next(ch) and _joins_prev(text[j])
            name = "medial" if joined and ahead else "final" if joined else "initial" if ahead else "isolated"
            out.append(forms.get(name) or forms.get("isolated") or ch)
        else:
            out.append(ch)
        prev = ch
        i += 1
    return "".join(out)


def visual(text: str, rtl: bool) -> str:
    """One line of shaped text in the order it is drawn, left to right."""
    if not rtl and not ARABIC.search(text):
        return text
    from fpdf.bidi import BidiParagraph
    from fpdf.enums import TextDirection
    return BidiParagraph(text=text, base_direction=TextDirection.RTL if rtl else TextDirection.LTR).get_reordered_string()
