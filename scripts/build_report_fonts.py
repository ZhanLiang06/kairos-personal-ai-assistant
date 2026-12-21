"""
Build the TrueType fonts the report charts and PDFs use, from the web app's own fonts.

The frontend ships its fonts as .woff/.woff2 through @fontsource. matplotlib and
reportlab both want plain TrueType, so this converts the handful of faces the
reports use into `src/notify/fonts/`, which is committed. Variable faces
(Archivo, Martian Mono) are pinned to one static weight on the way.

Run it again only when the web app's fonts change:

    uv run --with brotli python -m scripts.build_report_fonts [path/to/web/node_modules]

brotli is only needed here, to read .woff2, so it is not a project dependency.
Every face is under the SIL Open Font License, which allows this redistribution;
the licence text is copied next to the fonts.
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_ROOT / "src" / "notify" / "fonts"

# output file -> (package path inside node_modules, file, variable axis pins)
FACES: dict[str, tuple[str, str, dict[str, float] | None]] = {
    "Archivo-Bold.ttf": (
        "@fontsource-variable/archivo",
        "archivo-latin-wdth-normal.woff2",
        {"wght": 700, "wdth": 100},
    ),
    "IBMPlexSans-Regular.ttf": ("@fontsource/ibm-plex-sans", "ibm-plex-sans-latin-400-normal.woff", None),
    "IBMPlexSans-SemiBold.ttf": ("@fontsource/ibm-plex-sans", "ibm-plex-sans-latin-600-normal.woff", None),
    "IBMPlexMono-Regular.ttf": ("@fontsource/ibm-plex-mono", "ibm-plex-mono-latin-400-normal.woff", None),
    "IBMPlexMono-SemiBold.ttf": ("@fontsource/ibm-plex-mono", "ibm-plex-mono-latin-600-normal.woff", None),
    "ChakraPetch-Bold.ttf": ("@fontsource/chakra-petch", "chakra-petch-latin-700-normal.woff", None),
    "ZenKakuGothicNew-Regular.ttf": (
        "@fontsource/zen-kaku-gothic-new",
        "zen-kaku-gothic-new-latin-400-normal.woff",
        None,
    ),
    "ZenKakuGothicNew-Bold.ttf": (
        "@fontsource/zen-kaku-gothic-new",
        "zen-kaku-gothic-new-latin-700-normal.woff",
        None,
    ),
    "MartianMono-Regular.ttf": (
        "@fontsource-variable/martian-mono",
        "martian-mono-latin-wght-normal.woff2",
        {"wght": 400},
    ),
    "MartianMono-SemiBold.ttf": (
        "@fontsource-variable/martian-mono",
        "martian-mono-latin-wght-normal.woff2",
        {"wght": 600},
    ),
}


def build(node_modules: Path) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    licences: dict[str, str] = {}
    for output, (package, filename, pins) in FACES.items():
        source = node_modules / package / "files" / filename
        font = TTFont(source)
        if pins is not None:
            font = instantiateVariableFont(font, pins, updateFontNames=False)
        # Written as plain sfnt, which is what TrueType readers expect.
        font.flavor = None
        font.save(OUT_DIR / output)
        print(f"{output:32} <- {package}/{filename}")

        licence = node_modules / package / "LICENSE"
        if licence.exists():
            licences[package] = licence.read_text(encoding="utf-8")

    with open(OUT_DIR / "OFL.txt", "w", encoding="utf-8") as handle:
        for package, text in sorted(licences.items()):
            handle.write(f"===== {package} =====\n\n{text.strip()}\n\n")


if __name__ == "__main__":
    default = PROJECT_ROOT / "web" / "node_modules"
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else default)
