"""Translations. English is the source language; French and Arabic catalogs live in lang_fr.py / lang_ar.py.

    _("Save")                       -> translated text
    _("{0} of {1} done", a, b)      -> translated template, then str.format
    N_("Sick day")                  -> marks a string defined at import time; translate it where it is shown
    dt(day, "%a %b %d")             -> date with localized day / month names and word order
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Union

LANGS = {"en": "English", "fr": "Français", "ar": "العربية"}
RTL = {"ar"}
SETTING = "device_lang"  # stored on each device (not synced)

_lang = "en"
_cat: dict[str, str] = {}
_EDGE = re.compile(r"^([\s·•—–\-:,.()]*)(.*?)([\s·•—–\-:,.()…]*)$", re.S)


def set_lang(code: str) -> None:
    global _lang, _cat
    _lang = code if code in LANGS else "en"
    if _lang == "fr":
        from .lang_fr import T
    elif _lang == "ar":
        from .lang_ar import T
    else:
        T = {}
    _cat = T


def load(db) -> str:
    try:
        set_lang(db.get_setting(SETTING) or "en")
    except Exception:  # noqa: BLE001
        set_lang("en")
    return _lang


def lang() -> str:
    return _lang


def is_rtl() -> bool:
    return _lang in RTL


def _lookup(s: str) -> str:
    t = _cat.get(s)
    if t is not None:
        return t
    m = _EDGE.match(s)
    if m and m.group(2) and m.group(2) != s:
        t = _cat.get(m.group(2))
        if t is not None:
            return m.group(1) + t + m.group(3)
    return s


def _(s: str, *args, **kw) -> str:
    t = _lookup(s) if _cat else s
    if args or kw:
        try:
            return t.format(*args, **kw)
        except (IndexError, KeyError, ValueError):
            return s.format(*args, **kw)
    return t


def arrow() -> str:
    """A "from → to" arrow that points the reading direction."""
    return "←" if _lang in RTL else "→"


def N_(s: str) -> str:
    return s


def E_(s: str, *args) -> str:
    """Text saved in the database (synced between devices that may use different languages): keep it in
    English and translate it where it is shown, with `stored()`."""
    return s.format(*args) if args else s


_PH = re.compile(r"\{(\d+)(?::[^}]*)?\}")
_patterns: dict[str, list] = {}
# The texts with a value inside that are saved with E_(). Only these are recognized again by stored(): trying the whole
# catalog would turn a reward the user named "On holiday" into a translation of "On {0}".
STORED = ("Weekly review of {0}", "Habit “{0}”: weekly target reached", "grand task finished {0}d early",
          "{0}d before deadline", "{0} faster than estimated", "“{0}” — {1}", "Outstanding day ({0}/100)",
          "Solid day ({0}/100)", "Extra effort: {0} beyond the plan", "{0}-day streak 🔥", "Redeemed: {0}",
          "{0} — not scored.")


def _templates() -> list:
    if _lang not in _patterns:
        out = []
        for k in STORED:
            if k not in _cat:  # kept without its edges, like every text
                k = _EDGE.match(k).group(2)
            v = _cat.get(k, k)
            parts, pos = [], 0
            for m in _PH.finditer(k):
                parts.append(re.escape(k[pos:m.start()]) + f"(?P<g{m.group(1)}_{len(parts)}>.+?)")
                pos = m.end()
            out.append((re.compile("".join(parts) + re.escape(k[pos:]) + "$", re.S), v))
        _patterns[_lang] = out
    return _patterns[_lang]


def stored(s: str) -> str:
    """Translate English text that was saved with `E_()` (for example reward reasons)."""
    if not _cat or not s:
        return s
    m = re.match(r"^“(.*)” — (.+)$", s, re.S)
    if m:  # a finished task's reward: “title” — reason, reason
        sep = "، " if _lang == "ar" else ", "
        return _("“{0}” — {1}", m.group(1), sep.join(stored(x) for x in m.group(2).split(", ")))
    t = _lookup(s)
    if t != s:
        return t
    e = _EDGE.match(s)
    core = e.group(2) if e and e.group(2) else s
    for rx, tr in _templates():
        mm = rx.match(core)
        if mm:
            vals = {int(k[1:].split("_")[0]): v for k, v in mm.groupdict().items()}
            out = _PH.sub(lambda g: vals.get(int(g.group(1)), g.group(0)), tr)
            return (e.group(1) + out + e.group(3)) if e and e.group(2) else out
    return s


def plural(n: int, one: str, many: str) -> str:
    """_n-style helper: `plural(n, "{0} day", "{0} days")`."""
    return _(one if n == 1 else many, n)


# ---------------------------------------------------------------------------
# dates and durations
# ---------------------------------------------------------------------------
_NAMES = {
    "en": {
        "A": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "a": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "B": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December"],
        "b": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    },
    "fr": {
        "A": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
        "a": ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."],
        "B": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
              "novembre", "décembre"],
        "b": ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."],
    },
    "ar": {
        "A": ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
        "a": ["اثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت", "أحد"],
        "B": ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان", "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر",
              "ديسمبر"],
        "b": ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان", "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر",
              "ديسمبر"],
    },
}


def day_name(d: Union[date, int], short: bool = False) -> str:
    wd = d if isinstance(d, int) else d.weekday()
    return _NAMES[_lang]["a" if short else "A"][wd]


def month_name(m: int, short: bool = False) -> str:
    return _NAMES[_lang]["b" if short else "B"][m - 1]


def dt(d: Union[date, datetime, None], spec: str) -> str:
    """strftime with localized names and, in French / Arabic, day-before-month order."""
    if d is None:
        return "—"
    if _lang != "en":
        spec = (spec.replace("%A, ", "%A ").replace("%d, %Y", "%d %Y")
                .replace("%b %d", "%d %b").replace("%B %d", "%d %B")
                .replace("%d", "%-d"))
    names = _NAMES[_lang]
    out, i = [], 0
    while i < len(spec):
        c = spec[i]
        if c == "%" and i + 1 < len(spec):
            k = spec[i + 1]
            if k == "-" and i + 2 < len(spec) and spec[i + 2] == "d":
                out.append(str(d.day))
                i += 3
                continue
            if k in "Aa":
                out.append(names[k][d.weekday()])
            elif k in "Bb":
                out.append(names[k][d.month - 1])
            else:
                out.append(d.strftime("%" + k))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


UNITS = {"en": ("h", "m"), "fr": ("h", "min"), "ar": ("س", "د")}


def units() -> tuple[str, str]:
    return UNITS[_lang]
