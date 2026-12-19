"""Lifer logo: writes src/assets/logo.svg, icon.png, icon_android.png and packaging/windows/Lifer.ico.

Run with .venv/bin/python packaging/make_icons.py (resvg_py comes with flet-cli)."""
import io, sys
from pathlib import Path
from PIL import Image
from resvg_py import svg_to_bytes

ASSETS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "src" / "assets"
BG = "#111318"
MARK = ('<path d="M26 22V74H78" fill="none" stroke="#e9ebf0" stroke-width="8" stroke-linecap="round" '
        'stroke-linejoin="round"/>'
        '<rect x="38" y="25" width="24" height="10" rx="5" fill="#338ced"/>'
        '<rect x="48" y="40" width="28" height="10" rx="5" fill="#9887ef"/>'
        '<rect x="40" y="55" width="34" height="10" rx="5" fill="#22c55e"/>')
TILE = (f'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
        f'<rect width="100" height="100" rx="22" fill="{BG}"/>{MARK}</svg>\n')
# Android adaptive icon: full-bleed square (the launcher cuts its own shape); the mark,
# whose box is x 22..82 / y 18..78, is scaled into the central safe zone.
s = 0.45 * 100 / 60  # farthest corner ~32% from the centre: inside a circular mask
ANDROID = (f'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
           f'<rect width="100" height="100" fill="{BG}"/>'
           f'<g transform="translate(50 50) scale({s:.4f}) translate(-52 -48)">{MARK}</g></svg>\n')


def png(svg: str, size: int) -> Image.Image:
    data = svg_to_bytes(svg_string=svg, width=size, height=size)
    return Image.open(io.BytesIO(bytes(data))).convert("RGBA")


(ASSETS / "logo.svg").write_text(TILE, encoding="utf-8")
png(TILE, 1024).save(ASSETS / "icon.png")
png(ANDROID, 1024).save(ASSETS / "icon_android.png")
ICO = Path(__file__).resolve().parent / "windows" / "Lifer.ico"
ICO.parent.mkdir(exist_ok=True)
png(TILE, 256).save(ICO, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("written", sorted(p.name for p in ASSETS.iterdir() if p.is_file()))
