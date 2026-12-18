"""Render the style samples from another elevation source, to compare it with Copernicus GLO-30.

    .venv\\Scripts\\python scripts\\compare_dem.py NAME SOURCE [SOURCE ...] [--samples flat,alps] [--box lon0,lat0,lon1,lat1]

SOURCE is a GeoTIFF path, a glob of tiles, or a URL of a Cloud-Optimized GeoTIFF (read with HTTP range requests).
NAME "copernicus" or "fabdem" uses the app's own reader with that elevation-data setting. Only detailed reads (pixels under 150 m) use SOURCE, so the flat-terrain
boost and palette span stay those of Copernicus and the images differ only in terrain texture. Images go to output\\dem_compare\\<sample>_<NAME>.png; run it once per
source in a fresh process (the engine caches elevation in memory).
"""
import argparse
import glob
import math
import sys
import time
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from euro import dem, poster  # noqa: E402

OUT = ROOT / "output" / "dem_compare"


def open_source(s):
    if s.startswith(("http://", "https://")):
        return "/vsicurl/" + s
    return s


def make_reader(sources):
    paths = []
    for s in sources:
        paths += sorted(glob.glob(s)) if any(c in s for c in "*?[") else [open_source(s)]

    def read_grid(grid, progress=None):
        dst = np.full((grid.h, grid.w), np.nan, np.float32)
        gb = (grid.x0, grid.y1 - grid.h * grid.ps, grid.x0 + grid.w * grid.ps, grid.y1)
        for p in paths:
            with rasterio.open(p) as src:
                b = transform_bounds(grid.crs, src.crs, *gb, densify_pts=41)
                fw = from_bounds(*b, transform=src.transform)
                c0, r0 = max(math.floor(fw.col_off) - 2, 0), max(math.floor(fw.row_off) - 2, 0)
                c1 = min(math.ceil(fw.col_off + fw.width) + 2, src.width)
                r1 = min(math.ceil(fw.row_off + fw.height) + 2, src.height)
                if c1 <= c0 or r1 <= r0:       # no overlap
                    continue
                win = Window(c0, r0, c1 - c0, r1 - r0)
                # source pixel size in metres (degrees -> metres at this latitude), to read through the overviews
                res = abs(src.res[0])
                if src.crs.is_geographic:
                    lat = (b[1] + b[3]) / 2
                    res *= 111320 * math.cos(math.radians(lat))
                f = max(1, int(grid.ps / res / 1.2))
                oh, ow = max(1, int(win.height // f)), max(1, int(win.width // f))
                arr = src.read(1, window=win, out_shape=(oh, ow), resampling=Resampling.average).astype(np.float32)
                if src.nodata is not None:
                    arr[arr == src.nodata] = np.nan
                tr = src.window_transform(win) * rasterio.Affine.scale(win.width / ow, win.height / oh)
                sub = np.full_like(dst, np.nan)
                reproject(arr, sub, src_transform=tr, src_crs=src.crs, dst_transform=grid.transform, dst_crs=grid.crs,
                          src_nodata=np.nan, dst_nodata=np.nan, resampling=Resampling.average)
                ok = ~np.isnan(sub)
                dst[ok] = sub[ok]
        np.nan_to_num(dst, copy=False, nan=0.0)
        return dst, "alt"
    return read_grid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("sources", nargs="*")
    ap.add_argument("--samples", default="flat,alps,coast")
    ap.add_argument("--size", default="720x460")
    a = ap.parse_args()
    app_src = a.name if a.name in dem.SOURCES else "copernicus"
    if a.name not in dem.SOURCES:
        # only the detailed reads use the other source; the coarse whole-area statistics (flat-terrain boost,
        # palette span) stay on Copernicus, so the images differ only in terrain texture
        orig, alt = dem.read_grid, make_reader(a.sources)
        dem.read_grid = lambda g, p=None, src=None: alt(g, p) if g.ps < 150 else orig(g, p, "copernicus")
    OUT.mkdir(parents=True, exist_ok=True)
    w, h = map(int, a.size.split("x"))
    for k in a.samples.split(","):
        t = time.time()
        im, info = poster.style_sample(k, {"dem_source": app_src}, w, h)
        im.save(OUT / f"{k}_{a.name}.png")
        print(f"{k:6s} {a.name}: {time.time() - t:5.1f} s  exaggeration ×{info['exaggeration']}  relief {info['relief']} m",
              flush=True)


if __name__ == "__main__":
    main()
