"""Render the landing page's social preview, landing/og-image.png (#346).

The image is drawn in landing/og-image.svg; this renders it to the 1200x630
PNG that Open Graph and Twitter cards need (they don't take SVG), with a
headless Chrome or Chromium, and checks the result's size. Commit both files.

    uv run python scripts/render_og_image.py            # finds Chrome
    CHROME=/path/to/chrome uv run python scripts/render_og_image.py

Fonts come from the machine it runs on, so the PNG can differ slightly from
one machine to the next; the test checks its size, not its pixels.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SVG = ROOT / "landing" / "og-image.svg"
PNG = ROOT / "landing" / "og-image.png"
SIZE = (1200, 630)

CANDIDATES = [
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def find_chrome() -> str:
    for candidate in [os.environ.get("CHROME", ""), *CANDIDATES]:
        if candidate and (shutil.which(candidate) or Path(candidate).is_file()):
            return shutil.which(candidate) or candidate
    raise SystemExit("No Chrome or Chromium found: set CHROME to its path.")


def png_size(path: Path) -> tuple[int, int]:
    """Width and height from the PNG header (the IHDR chunk)."""
    header = path.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"{path} is not a PNG")
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def render(svg: Path = SVG, png: Path = PNG) -> None:
    chrome = find_chrome()
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                f"--user-data-dir={profile}",
                f"--window-size={SIZE[0]},{SIZE[1]}",
                f"--screenshot={png}",
                svg.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    if png_size(png) != SIZE:
        raise SystemExit(f"{png} is {png_size(png)}, not {SIZE}")


def main() -> int:
    render()
    print(f"Rendered {PNG.relative_to(ROOT)} ({SIZE[0]}x{SIZE[1]}) from {SVG.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
