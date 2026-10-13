#!/usr/bin/env python3
"""Tile every take's GIF of one clip into a single PNG: one row per take, eight
evenly spaced frames per row. The fastest way to compare 6 takes side by side.

    python3 gif_grid.py gifs/StandTurnL90 sheets/StandTurnL90.png

Expects <dir>/<Clip>_NN.gif as written by make_gif.py.
"""
import glob
import os
import sys

from PIL import Image, ImageDraw

COLS, CELL = 8, 170


def main(gif_dir, out_png):
    gifs = sorted(glob.glob(os.path.join(gif_dir, "*_[0-9][0-9].gif")))
    if not gifs:
        raise SystemExit(f"no take GIFs in {gif_dir}")
    sheet = Image.new("RGB", (COLS * CELL, len(gifs) * CELL), "white")
    draw = ImageDraw.Draw(sheet)
    for row, path in enumerate(gifs):
        gif = Image.open(path)
        n = gif.n_frames
        for col in range(COLS):
            gif.seek(round(col * (n - 1) / (COLS - 1)))
            sheet.paste(gif.convert("RGB").resize((CELL, CELL)), (col * CELL, row * CELL))
        draw.text((4, row * CELL + 4), path[-6:-4], fill="red")
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    sheet.save(out_png)
    print(out_png)


if __name__ == "__main__":
    main(*sys.argv[1:3])
