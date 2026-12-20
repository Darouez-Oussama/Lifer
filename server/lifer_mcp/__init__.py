"""Lifer MCP server: use your Lifer accounts from Claude (claude.ai chat and Projects).

It keeps its own copy of each account (one SQLite file, like the app) and syncs it with your Turso databases, so
the phone and the PC see what Claude changed. See docs/MCP.md.
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:  # the app's domain code (src/lifer) is imported as is
    sys.path.insert(0, str(SRC))

__version__ = "1.0.0"
