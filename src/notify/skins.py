"""
The Kairos skins, as the report email, charts and PDF need them.

Colours are read straight out of `web/src/styles/base.css` rather than copied,
so a palette change in the web app reaches the emails without anyone
remembering to mirror it. Fonts are the TrueType copies in `fonts/`, built
from the web app's own files by `scripts/build_report_fonts.py`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.core.paths import PROJECT_ROOT

BASE_CSS = PROJECT_ROOT / "web" / "src" / "styles" / "base.css"
FONT_DIR = Path(__file__).resolve().parent / "fonts"

SKINS = ("telemetry", "edgerunner", "pink")
MODES = ("dark", "light")

# The tokens a report uses, by CSS custom property name.
TOKENS = (
    "bg",
    "bg-alt",
    "surface",
    "surface-2",
    "line",
    "line-strong",
    "text",
    "muted",
    "faint",
    "accent",
    "accent-ink",
    "accent-soft",
    "pace-fast",
    "pace-good",
    "pace-warn",
    "pace-over",
)


@dataclass(frozen=True)
class Fonts:
    """TrueType files for charts and PDFs, and CSS stacks for the email."""

    display: str
    body: str
    body_bold: str
    data: str
    data_bold: str
    css_display: str
    css_body: str
    css_data: str


# Email apps mostly ignore web fonts, so each stack names the Kairos face first
# (used where it happens to be installed) and falls back to system faces with a
# similar feel.
_TELEMETRY_FONTS = Fonts(
    display="Archivo-Bold.ttf",
    body="IBMPlexSans-Regular.ttf",
    body_bold="IBMPlexSans-SemiBold.ttf",
    data="IBMPlexMono-Regular.ttf",
    data_bold="IBMPlexMono-SemiBold.ttf",
    css_display="'Archivo', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif",
    css_body="'IBM Plex Sans', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif",
    css_data="'IBM Plex Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace",
)

_EDGERUNNER_FONTS = Fonts(
    display="ChakraPetch-Bold.ttf",
    body="ZenKakuGothicNew-Regular.ttf",
    body_bold="ZenKakuGothicNew-Bold.ttf",
    data="MartianMono-Regular.ttf",
    data_bold="MartianMono-SemiBold.ttf",
    css_display="'Chakra Petch', 'Bahnschrift', 'Segoe UI', Arial, sans-serif",
    css_body="'Zen Kaku Gothic New', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif",
    css_data="'Martian Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace",
)


@dataclass(frozen=True)
class Skin:
    name: str
    mode: str
    colors: dict[str, str]
    fonts: Fonts

    def __getitem__(self, token: str) -> str:
        return self.colors[token]

    @property
    def is_dark(self) -> bool:
        return self.mode == "dark"

    @property
    def is_edgerunner(self) -> bool:
        return self.name == "edgerunner"

    @property
    def rounded(self) -> bool:
        """Pink rounds its panels; the other two keep hard corners."""
        return self.name == "pink"

    def font_path(self, filename: str) -> Path:
        return FONT_DIR / filename

    def label(self, text: str) -> str:
        """Section labels in the skin's voice: edgerunner shouts in `// CAPS`."""
        return f"// {text.upper()}" if self.is_edgerunner else text.lower()


_BLOCK = re.compile(r"(?P<selectors>[^{}]+)\{(?P<body>[^{}]*)\}")
_DECLARATION = re.compile(r"--(?P<name>[a-z0-9-]+)\s*:\s*(?P<value>[^;]+);")
_SELECTOR = re.compile(r'\[data-theme="(?P<skin>\w+)"\]\[data-mode="(?P<mode>\w+)"\]')


@lru_cache(maxsize=1)
def _palettes() -> dict[tuple[str, str], dict[str, str]]:
    css = re.sub(r"/\*.*?\*/", "", BASE_CSS.read_text(encoding="utf-8"), flags=re.S)
    palettes: dict[tuple[str, str], dict[str, str]] = {}

    for block in _BLOCK.finditer(css):
        keys = [(m["skin"], m["mode"]) for m in _SELECTOR.finditer(block["selectors"])]
        if not keys:
            continue
        values = {
            m["name"]: m["value"].strip()
            for m in _DECLARATION.finditer(block["body"])
            if m["name"] in TOKENS
        }
        for key in keys:
            palettes.setdefault(key, {}).update(values)

    return palettes


def get_skin(name: str, mode: str) -> Skin:
    """The skin a user last picked, falling back to telemetry dark if it is unknown."""
    if name not in SKINS:
        name = "telemetry"
    if mode not in MODES:
        mode = "dark"

    colors = _palettes().get((name, mode))
    if colors is None or any(token not in colors for token in TOKENS):
        missing = [token for token in TOKENS if not colors or token not in colors]
        raise RuntimeError(f"base.css has no complete palette for {name}/{mode}: {missing}")

    fonts = _EDGERUNNER_FONTS if name == "edgerunner" else _TELEMETRY_FONTS
    return Skin(name=name, mode=mode, colors=dict(colors), fonts=fonts)
