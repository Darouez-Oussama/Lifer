"""Every translatable string has a French and an Arabic translation with the same placeholders."""
import ast
import re
import string
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lifer import i18n  # noqa: E402
from lifer.lang_ar import T as AR  # noqa: E402
from lifer.lang_fr import T as FR  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src" / "lifer"


def _keys() -> dict:
    keys = {}
    for f in sorted(SRC.rglob("*.py")):
        if f.name.startswith("lang_"):
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("_", "N_", "E_", "plural"):
                for a in (n.args[1:3] if n.func.id == "plural" else n.args[:1]):
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        keys.setdefault(a.value, f"{f.relative_to(SRC)}:{n.lineno}")
    return keys


def _core(s: str) -> str:
    m = i18n._EDGE.match(s)
    return m.group(2) if m and m.group(2) else s


def _fields(s: str) -> list:
    return sorted((name, spec) for _, name, spec, _ in string.Formatter().parse(s) if name is not None)


KEYS = _keys()


@pytest.mark.parametrize("name,cat", [("fr", FR), ("ar", AR)])
def test_catalog_covers_every_string(name, cat):
    missing = [f"{loc}: {k!r}" for k, loc in KEYS.items() if k not in cat and _core(k) not in cat]
    assert not missing, f"{len(missing)} strings missing in lang_{name}:\n" + "\n".join(missing)


@pytest.mark.parametrize("name,cat", [("fr", FR), ("ar", AR)])
def test_placeholders_match(name, cat):
    bad = [k for k, v in cat.items() if _fields(k) != _fields(v)]
    assert not bad, f"placeholders differ in lang_{name}: {bad}"


def test_catalogs_have_no_stale_keys():
    used = set(KEYS) | {_core(k) for k in KEYS}
    assert not set(FR) - used, sorted(set(FR) - used)
    assert set(FR) == set(AR), sorted(set(FR) ^ set(AR))


def test_stored_texts_with_values_are_declared():
    """E_("… {0} …") is translated back from the database only when it is listed in i18n.STORED."""
    used = set()
    for p in (Path(__file__).resolve().parents[1] / "src" / "lifer").rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "E_" and "{" in n.args[0].value:
                used.add(n.args[0].value)
    assert used and used <= set(i18n.STORED)


def test_translate_and_dates():
    try:
        i18n.set_lang("fr")
        assert i18n._("Save") == "Enregistrer"
        assert i18n._("Rest well.") == "Repose-toi bien."  # edge punctuation is kept
        assert i18n._("Logged {0}", "1h") == "1h enregistré"
        assert i18n.dt(date(2026, 3, 5), "%a %b %d") == "jeu. 5 mars"
        assert i18n.dt(date(2026, 3, 5), "%A, %B %d, %Y") == "jeudi 5 mars 2026"
        from lifer.planner import fmt_min
        assert fmt_min(90) == "1h30" and fmt_min(45) == "45min"
        # texts saved in English are translated where shown
        assert i18n.stored("Redeemed: Movie night") == "Échangé : Movie night"
        assert i18n.stored("Outstanding day (96/100)") == "Journée exceptionnelle (96/100)"
        assert i18n.stored("“Chapter 1” — 2d before deadline, on time") == "« Chapter 1 » — 2 j avant l'échéance, à temps"
        assert i18n.stored("free text from an old version") == "free text from an old version"
        i18n.set_lang("ar")
        assert fmt_min(90) == "1س 30د"
        assert i18n.stored("3-day streak 🔥") == "سلسلة 3 أيام 🔥"
        assert i18n.is_rtl()
        assert i18n.dt(date(2026, 3, 5), "%d %B") == "5 مارس"
        assert re.search("[\u0600-\u06ff]", i18n._("Settings"))
    finally:
        i18n.set_lang("en")
    assert i18n._("Save") == "Save" and not i18n.is_rtl()
    assert i18n.dt(date(2026, 3, 5), "%a %b %d") == "Thu Mar 05"
