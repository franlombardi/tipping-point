"""Builds docs/demo/demo.gif from the frames that frontend/scripts/record-demo.mjs saved.

Run from backend/:  uv run python -m tools.make_gif
"""

import json
from pathlib import Path

from PIL import Image

DEMO = Path(__file__).resolve().parents[2] / "docs" / "demo"
FRAMES = DEMO / ".frames"
WIDTH = 960  # pixels; wide enough to read, small enough for a README
MAX_MAP_FRAMES = 14  # the map part is sped up to about this many frames


def pick(frames: list[dict]) -> list[dict]:
    """Thin the long map part (the frames at the start) so the GIF stays short; keep the rest."""
    n = next((i for i, f in enumerate(frames) if f["ms"] > 400), len(frames))
    map_part, rest = frames[:n], frames[n:]
    if len(map_part) > MAX_MAP_FRAMES:
        step = len(map_part) / MAX_MAP_FRAMES
        map_part = [map_part[int(i * step)] for i in range(MAX_MAP_FRAMES)]
    return map_part + rest


def main() -> None:
    frames = pick(json.loads((FRAMES / "frames.json").read_text(encoding="utf-8")))
    images = []
    for f in frames:
        img = Image.open(FRAMES / f["file"]).convert("RGB")
        if "row" in f:  # stack the slider row that was moved under the result
            row = Image.open(FRAMES / f["row"]).convert("RGB")  # same scale as the result
            inset = img.width // 30  # line it up with the card's padding
            both = Image.new("RGB", (img.width, img.height + row.height + inset), "white")
            both.paste(img, (0, 0))
            both.paste(row, (inset, img.height))
            img = both
        size = (WIDTH, round(img.height * WIDTH / img.width))
        images.append(img.resize(size, Image.Resampling.LANCZOS))
    height = max(img.height for img in images)
    canvas = []
    for img in images:
        page = Image.new("RGB", (WIDTH, height), "white")
        page.paste(img, (0, (height - img.height) // 2))
        canvas.append(
            page.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        )
    out = DEMO / "demo.gif"
    canvas[0].save(
        out,
        save_all=True,
        append_images=canvas[1:],
        duration=[f["ms"] for f in frames],
        loop=0,
        optimize=True,
    )
    seconds = sum(f["ms"] for f in frames) / 1000
    size_mb = out.stat().st_size / 1_000_000
    print(f"Saved {out} ({len(canvas)} frames, {seconds:.0f} s, {size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
