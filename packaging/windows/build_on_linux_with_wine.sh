#!/bin/bash
# Makes dist/windows/Lifer.exe on Linux, without root: Ubuntu's wine packages unpacked locally +
# the official Windows Python (nuget) + flet pack. Record of the steps used on 2026-12-19 (Ubuntu 22.04).
set -e
cd "$(dirname "$0")/../.."
PROJ=$PWD
W=${LIFER_WINE_DIR:-$HOME/.cache/lifer-wine}
R=$W/root
mkdir -p "$W/debs" "$R"
if [ ! -x "$R/usr/lib/wine/wine64" ]; then
  (cd "$W/debs" && apt-get download wine64 libwine fonts-wine wine)
  for d in "$W"/debs/*.deb; do dpkg -x "$d" "$R"; done
  sed -i "s|^wineserver32=/usr|wineserver32=$R/usr|; s|^wineserver64=/usr|wineserver64=$R/usr|" "$R/usr/lib/wine/wineserver"
fi
export LD_LIBRARY_PATH=$R/usr/lib/x86_64-linux-gnu WINEDLLPATH=$R/usr/lib/x86_64-linux-gnu/wine
export WINESERVER=$R/usr/lib/wine/wineserver WINEPREFIX=$W/prefix WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml=" DISPLAY=
WINE=$R/usr/lib/wine/wine64
C=$WINEPREFIX/drive_c
SP=$C/py/Lib/site-packages
if [ ! -f "$C/py/python.exe" ]; then
  $WINE wineboot -i >/dev/null 2>&1 || true
  curl -sSL -o "$W/python.nupkg" https://www.nuget.org/api/v2/package/python/3.11.9
  python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$W/python.nupkg" "$W/pkg"
  mkdir -p "$C/py" && cp -r "$W"/pkg/tools/* "$C/py/"
fi
# no console under wine: run modules through pythonw with the output in a log file
cat > "$C/run.py" <<'PY'
import runpy, sys, traceback
log = open(sys.argv[1], "w", buffering=1, encoding="utf-8"); sys.stdout = sys.stderr = log
mod, sys.argv = sys.argv[2], [sys.argv[2]] + sys.argv[3:]
try:
    runpy.run_module(mod, run_name="__main__", alter_sys=True); print("EXIT CODE: 0")
except SystemExit as e:
    print(f"EXIT CODE: {e.code or 0}")
except BaseException:
    traceback.print_exc(); print("EXIT CODE: 1")
PY
wpy() { log=$1; shift; $WINE 'C:\py\pythonw.exe' 'C:\run.py' "C:\\$log" "$@" </dev/null >/dev/null 2>&1; tail -3 "$C/$log"; }
[ -d "$SP/flet" ] || { wpy ensurepip.log ensurepip --upgrade; wpy pip.log pip install --no-warn-script-location "flet[all]==1.1.4" certifi tzdata fpdf2==2.8.9 pyinstaller; }
# the Flet window program, downloaded here (wine's own download of it breaks)
mkdir -p "$SP/flet_desktop/app"
[ -f "$SP/flet_desktop/app/flet-windows.zip" ] || \
  curl -sSL -o "$SP/flet_desktop/app/flet-windows.zip" https://github.com/flet-dev/flet/releases/download/v1.1.4/flet-windows.zip
# wine 6 lacks imagehlp.CheckSumMappedFile: use pefile's checksum instead
python3 - "$SP/PyInstaller/utils/win32/winutils.py" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
a = '''    except Exception as e:
        raise RuntimeError("Failed to compute PE checksum!") from e'''
if a in s:
    s = s.replace(a, '''    except Exception:
        with pefile.PE(exe_path, fast_load=True) as _pe:
            checksum = _pe.generate_checksum()''')
    open(p, "w").write(s)
PY
VERSION=$(sed -n 's/^version *= *"\(.*\)"/\1/p' pyproject.toml | head -1)
P="Z:${PROJ//\//\\}"
cat > "$SP/lifer_pack.py" <<PY
import sys
from flet_cli.cli import main
P = r"$P"
sys.argv = ["flet", "pack", P + r"\src\main.py", "--name", "Lifer", "--icon", P + r"\packaging\windows\Lifer.ico",
            "--add-data", P + r"\src\assets;assets",
            "--add-data", P + r"\src\lifer\business\fonts;lifer\business\fonts", "--distpath", P + r"\dist\windows",
            "--product-name", "Lifer", "--product-version", "$VERSION", "--file-description", "Lifer - life planner",
            "-y", "--", "--workpath", r"C:\packwork", "--specpath", r"C:\packwork"]
main()
PY
wpy pack.log lifer_pack
cp packaging/windows/HOW-TO-INSTALL.txt dist/windows/
echo "Built dist/windows/Lifer.exe $VERSION"
