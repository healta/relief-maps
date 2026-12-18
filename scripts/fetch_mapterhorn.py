"""Mosaic Mapterhorn terrain tiles (Terrarium-encoded WebP, Web Mercator) for a lon/lat box into one GeoTIFF.

    .venv\\Scripts\\python scripts\\fetch_mapterhorn.py OUT.tif lon0 lat0 lon1 lat1 [--zoom 12]

Heights: R*256 + G + B/256 - 32768 (metres). For comparisons with scripts\\compare_dem.py only.
"""
import argparse
import io
import math
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin

URL = "https://tiles.mapterhorn.com/{z}/{x}/{y}.webp"
R = 6378137.0


def tile_xy(lon, lat, z):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def fetch(z, x, y):
    req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={"User-Agent": "relief-maps-compare/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        a = np.asarray(Image.open(io.BytesIO(r.read())).convert("RGB")).astype(np.float32)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("box", nargs=4, type=float)
    ap.add_argument("--zoom", type=int, default=12)
    a = ap.parse_args()
    z = a.zoom
    lon0, lat0, lon1, lat1 = a.box
    x0, y0 = (int(math.floor(v)) for v in tile_xy(lon0, lat1, z))
    x1, y1 = (int(math.floor(v)) for v in tile_xy(lon1, lat0, z))
    xs, ys = range(x0, x1 + 1), range(y0, y1 + 1)
    print(f"zoom {z}: {len(xs)} x {len(ys)} = {len(xs) * len(ys)} tiles", flush=True)
    with ThreadPoolExecutor(8) as ex:
        tiles = dict(zip([(x, y) for y in ys for x in xs], ex.map(lambda t: fetch(z, *t), [(x, y) for y in ys for x in xs])))
    ts = next(iter(tiles.values())).shape[0]
    mos = np.zeros((len(ys) * ts, len(xs) * ts), np.float32)
    for (x, y), t in tiles.items():
        mos[(y - y0) * ts:(y - y0 + 1) * ts, (x - x0) * ts:(x - x0 + 1) * ts] = t
    world = 2 * math.pi * R
    px = world / (2 ** z * ts)
    tr = from_origin(-world / 2 + x0 * ts * px, world / 2 - y0 * ts * px, px, px)
    with rasterio.open(a.out, "w", driver="GTiff", width=mos.shape[1], height=mos.shape[0], count=1, dtype="float32",
                       crs="EPSG:3857", transform=tr, compress="deflate", tiled=True) as dst:
        dst.write(mos, 1)
    print(f"wrote {a.out}: {mos.shape[1]} x {mos.shape[0]} px, {px:.1f} m", flush=True)


if __name__ == "__main__":
    main()
