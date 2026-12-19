"""Colour tokens for dark & light modes (Plane-inspired slate UI)."""
from __future__ import annotations

from ..i18n import N_

from dataclasses import dataclass

import flet as ft

# Validated categorical palette (identity of grand tasks), fixed order.
SERIES_LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SERIES_DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
SERIES_NAMES = [N_("Blue"), N_("Orange"), N_("Aqua"), N_("Yellow"), N_("Magenta"), N_("Green"), N_("Violet"),
                N_("Red")]
# Sequential (heatmap) single hue, light -> dark
SEQ_DARK = ["#1d2330", "#173a66", "#1f5aa6", "#2f7de0", "#6aa8ff"]
SEQ_LIGHT = ["#eceff3", "#cfe0f7", "#94bdf0", "#4f93e6", "#1f63c4"]


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str
    side: str
    surface: str
    surface2: str
    surface3: str
    border: str
    text: str
    muted: str
    faint: str
    accent: str
    accent2: str
    good: str
    warn: str
    bad: str
    info: str
    series: tuple
    seq: tuple

    def soft(self, color: str, a: float = 0.14) -> str:
        return ft.Colors.with_opacity(a, color)

    def c(self, idx: int) -> str:
        return self.series[(idx or 0) % len(self.series)]

    def status(self, state: str) -> str:
        return {"done": self.good, "on_track": self.good, "at_risk": self.warn, "overdue": self.bad,
                "partial": self.warn, "missed": self.bad, "bonus": self.info, "idle": self.faint}.get(state, self.muted)


DARK = Palette(
    dark=True, bg="#0d0f13", side="#111318", surface="#15181e", surface2="#1b1f27", surface3="#232834",
    border="#252a34", text="#e9ebf0", muted="#8e96a8", faint="#5d6475",
    accent="#4c7dff", accent2="#8b5cf6", good="#22c55e", warn="#f5a524", bad="#f04848", info="#38bdf8",
    series=tuple(SERIES_DARK), seq=tuple(SEQ_DARK),
)
LIGHT = Palette(
    dark=False, bg="#f4f5f8", side="#ffffff", surface="#ffffff", surface2="#f3f4f7", surface3="#e9ebf0",
    border="#e3e6ec", text="#161a22", muted="#5c6475", faint="#9ba2b0",
    accent="#3a6cf4", accent2="#7c3aed", good="#16a34a", warn="#d97706", bad="#dc2626", info="#0284c7",
    series=tuple(SERIES_LIGHT), seq=tuple(SEQ_LIGHT),
)

FONT = "Inter"
AR_FONT = "Noto Sans Arabic"
EASE = ft.AnimationCurve.EASE_OUT_CUBIC
