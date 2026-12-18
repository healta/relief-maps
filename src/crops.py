"""Quick-look crops of a rendered poster: python src/crops.py <png> <outdir> [name=fx,fy ...]
fx, fy are positions as fractions of the page width (default: four spots used for Estonia)."""
import sys
from pathlib import Path
from PIL import Image
im = Image.open(sys.argv[1]); out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
W, H = im.size; stem = Path(sys.argv[1]).stem
im.resize((1600, int(1600 * H / W)), Image.Resampling.LANCZOS).save(out / f"{stem}_small.jpg", quality=90)
spots = {"se": (0.70, 0.70), "vooremaa": (0.62, 0.43), "klint": (0.66, 0.31), "west": (0.30, 0.52)}
if len(sys.argv) > 3:
    spots = {a.split("=")[0]: tuple(map(float, a.split("=")[1].split(","))) for a in sys.argv[3:]}
for name, (fx, fy) in spots.items():
    x, y = int(fx * W), int(fy * W); s = 800
    im.crop((x - s // 2, y - s // 2, x + s // 2, y + s // 2)).save(out / f"{stem}_{name}.jpg", quality=92)
