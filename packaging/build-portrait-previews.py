"""Generate small offline SVG previews from the bundled source portraits."""

from collections import defaultdict
from itertools import groupby
from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deskpet.animation.role_assets import PORTRAIT_PREVIEWS
from deskpet.animation.roster import ROSTER


def preview(image, size=32):
    image = image.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    image = image.convertToFormat(QImage.Format_RGBA8888)
    pixels = bytes(image.constBits())
    colors = [tuple(round(channel / 17) for channel in pixels[offset:offset + 3])
              if pixels[offset + 3] >= 128 else None for offset in range(0, len(pixels), 4)]
    paths = defaultdict(list)
    for y in range(size):
        x = 0
        for color, run in groupby(colors[y * size:(y + 1) * size]):
            width = len(list(run))
            if color is not None:
                paths[color].append(f"M{x} {y}h{width}v1h-{width}z")
            x += width
    shapes = []
    for color, runs in sorted(paths.items()):
        fill = "".join(f"{channel:x}" for channel in color)
        shapes.append(f'  <path fill="#{fill}" d="{"".join(runs)}"/>')
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 {size} {size}">',
        *shapes, "</svg>", "",
    ])


if __name__ == "__main__":
    assets = ROOT / "assets"
    output = assets / PORTRAIT_PREVIEWS
    output.mkdir(exist_ok=True)
    for profile in ROSTER.values():
        source = assets / "portraits" / f"{profile.asset}.png"
        image = QImage(str(source))
        if image.isNull():
            raise SystemExit(f"Unable to load portrait: {source}")
        (output / f"{profile.asset}.svg").write_text(preview(image), encoding="ascii")
