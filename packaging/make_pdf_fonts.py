"""Makes the small static fonts used in PDF documents (src/lifer/business/fonts/) from the app's fonts.

Run from the project folder after changing src/assets/fonts: python packaging/make_pdf_fonts.py
Inter is a variable font: cutting the two weights here, once, keeps PDF export fast on phones."""
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "lifer" / "business" / "fonts"
LATIN = [*range(0x20, 0x250), *range(0x2010, 0x2070), *range(0x20A0, 0x20C1), 0x2122, 0x2212, 0x2190, 0x2192]


def save(font: TTFont, unicodes, name: str) -> None:
    opt = subset.Options(layout_features=["kern"], name_IDs=["*"], notdef_outline=True)
    s = subset.Subsetter(opt)
    s.populate(unicodes=unicodes)
    s.subset(font)
    font.save(OUT / name)
    print(name, (OUT / name).stat().st_size // 1024, "KB")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    src = ROOT / "src" / "assets" / "fonts"
    for name, weight in (("Inter-Regular.ttf", 400), ("Inter-Bold.ttf", 700)):
        save(instancer.instantiateVariableFont(TTFont(src / "Inter.ttf"), {"opsz": 14, "wght": weight}), LATIN, name)
    arabic = [*range(0x600, 0x700), *range(0xFE70, 0xFF00), *range(0x20, 0x7F), 0xA0, 0xAB, 0xBB]
    save(TTFont(src / "NotoSansArabic.ttf"), arabic, "Arabic.ttf")


if __name__ == "__main__":
    main()
