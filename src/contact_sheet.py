"""All examples side by side with their names: python src/contact_sheet.py [dir]"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

import relief

ROOT = Path(__file__).resolve().parents[1]
src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "output" / "examples"
files = sorted(p for p in src.glob("*.png") if not p.name.startswith("_"))
cols, cell = 3, 1100
thumbs = []
for p in files:
    im = Image.open(p).convert("RGB")
    thumbs.append((p.stem, im.resize((cell, int(cell * im.height / im.width)), Image.Resampling.LANCZOS)))
ch = max(t.height for _, t in thumbs) + 60
rows = (len(thumbs) + cols - 1) // cols
sheet = Image.new("RGB", (cols * cell + (cols + 1) * 20, rows * ch + 20), "#111111")
dr = ImageDraw.Draw(sheet)
f = relief.font(34, 600)
for i, (name, t) in enumerate(thumbs):
    x, y = 20 + (i % cols) * (cell + 20), 20 + (i // cols) * ch
    sheet.paste(t, (x, y))
    dr.text((x, y + t.height + 42), name, font=f, fill="#dddddd", anchor="ls")
out = src / "_contact_sheet.jpg"
sheet.save(out, quality=88)
print(out)
