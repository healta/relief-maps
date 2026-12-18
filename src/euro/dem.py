"""Elevation on demand at several resolutions.

  FABDEM V1-2       (30/60 m)          bare earth (Copernicus GLO-30 with trees and buildings removed). Each 1-degree
                                       tile is cut out of Bristol's 10-degree zips with HTTP range requests and cached
                                       in data/europe/fabdem; the 60 m copies are averaged from it locally.
  GLO-30 full tiles (30 m)             where FABDEM has no tile, or with source="copernicus"; data/europe/dem
  GLO-30 overviews  (60/120/240 m)     read from the COGs over HTTP range requests, cached as small GeoTIFFs
  GLO-90 overview   (360 m)            for whole-country and continent previews
GLO-90 also stands in where GLO-30 has no public tile (Armenia and Azerbaijan; FABDEM has none there either).
Coarse levels stay Copernicus: FABDEM has no overviews, and at 120 m and coarser the canopy is mostly averaged out.
"""
import math
import os
import re
import shutil
import struct
import threading
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from affine import Affine
from rasterio.warp import Resampling, reproject, transform_bounds

from . import config as C

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")

BUCKET = {30: "https://copernicus-dem-30m.s3.amazonaws.com", 90: "https://copernicus-dem-90m.s3.amazonaws.com"}
LEVELS = [(30, 1, 30), (30, 2, 60), (30, 4, 120), (30, 8, 240), (90, 4, 360)]   # (product, factor, metres)
FAB_FACTORS = (1, 2)     # the GLO-30 levels (30 m, 60 m) that FABDEM replaces where it has the tile
SOURCES = ("fabdem", "copernicus")
_lists, _locks = {}, {}
_lock = threading.Lock()
_fab_streams = threading.Semaphore(12)   # parallel HTTP streams to Bristol's server
UA = {"User-Agent": "relief-maps/0.1"}


def tile_list(prod):
    if prod not in _lists:
        _lists[prod] = set((C.DATA / f"copdem{prod}_tiles.txt").read_text().split())
    return _lists[prod]


def tile_name(prod, lat, lon):
    return (f"Copernicus_DSM_COG_{10 if prod == 30 else 30}_{'N' if lat >= 0 else 'S'}{abs(lat):02d}_00_"
            f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}_00_DEM")


def fab_tiles():
    """{'N58E026': 'N50E020-N60E030_FABDEM_V1-2.zip', ...} (scripts/setup_data.py fabdem_index)."""
    if "fab" not in _lists:
        p = C.DATA / "fabdem_tiles.txt"
        _lists["fab"] = dict(ln.split() for ln in p.read_text().splitlines() if ln) if p.exists() else {}
    return _lists["fab"]


def fab_name(lat, lon):
    return f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}{'E' if lon >= 0 else 'W'}{abs(lon):03d}"


def source_for(ps, source="fabdem"):
    """Which data a read at pixel size ps uses (where FABDEM has the tile)."""
    prod, f, _ = level_for(ps)
    return "FABDEM" if source == "fabdem" and prod == 30 and f in FAB_FACTORS else "Copernicus"


def level_for(ps):
    """Coarsest level still finer than the target pixel size ps (m) / 1.2."""
    best = LEVELS[0]
    for lv in LEVELS:
        if lv[2] * 1.2 <= ps:
            best = lv
    return best


def _file_lock(key):
    with _lock:
        return _locks.setdefault(key, threading.Lock())


def ensure_tile(prod, name, f):
    """Local path of a tile at overview factor f (1 = full resolution), fetching it if needed."""
    if prod == "fab":
        return _ensure_fab(name, f)
    full = C.DEM_DIR / (name + ".tif" if prod == 30 else f"glo90/{name}.tif")
    target = full if f == 1 else C.DEM_OVR_DIR / f"{prod}x{f}" / f"{name}.tif"
    if target.exists():
        return target
    with _file_lock(str(target)):
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        url = f"{BUCKET[prod]}/{name}/{name}.tif"
        tmp = target.with_suffix(".part")
        if f == 1:
            req = urllib.request.Request(url, headers={"User-Agent": "relief-maps/0.1"})
            with urllib.request.urlopen(req, timeout=600) as r, open(tmp, "wb") as fh:
                shutil.copyfileobj(r, fh, 1 << 20)
        else:
            src_path = str(full) if full.exists() else "/vsicurl/" + url
            with rasterio.open(src_path) as s0:
                ovr = s0.overviews(1)
            level = ovr.index(f) if f in ovr else len(ovr) - 1
            with rasterio.open(src_path, overview_level=level) as src:
                arr = src.read(1).astype(np.float32)
                prof = dict(driver="GTiff", width=src.width, height=src.height, count=1, dtype="float32",
                            crs=src.crs, transform=src.transform, compress="deflate", predictor=3, tiled=True)
            with rasterio.open(tmp, "w", **prof) as dst:
                dst.write(arr, 1)
        tmp.replace(target)
    return target


def plan(lon0, lat0, lon1, lat1, ps, source="fabdem"):
    """[(prod, name, factor)] covering the box at a level suited to pixel size ps."""
    prod, f, _ = level_for(ps)
    fab = fab_tiles() if source == "fabdem" and prod == 30 and f in FAB_FACTORS else {}
    out = []
    for lat in range(math.floor(lat0), math.ceil(lat1)):
        for lon in range(math.floor(lon0), math.ceil(lon1)):
            n = tile_name(prod, lat, lon)
            if fab_name(lat, lon) in fab:
                out.append(("fab", fab_name(lat, lon), f))
            elif n in tile_list(prod):
                out.append((prod, n, f))
            elif prod == 30 and tile_name(90, lat, lon) in tile_list(90):
                out.append((90, tile_name(90, lat, lon), max([k for k in (1, 2, 4) if 90 * k * 1.2 <= ps] or [1])))
    return out


class Cancelled(Exception):
    """Raised from a progress callback (or its .stop() hook) to abandon work that is no longer wanted."""


def read_grid(grid, progress=None, source="fabdem"):
    """Elevation (m) on `grid` (relief.Grid, any CRS), area-averaged; sea / no tile -> 0. Returns (array, level).
    source "fabdem": bare earth at the 30 and 60 m levels where FABDEM has the tile; "copernicus": GLO-30 only."""
    lon0, lat0, lon1, lat1 = transform_bounds(grid.crs, "EPSG:4326", grid.x0, grid.y1 - grid.h * grid.ps,
                                              grid.x0 + grid.w * grid.ps, grid.y1, densify_pts=41)
    jobs = plan(lon0, max(lat0, -89.9), lon1, min(lat1, 89.9), grid.ps, source)
    done = [0]
    stop = getattr(progress, "stop", None)

    def get(job):
        if stop and stop():
            raise Cancelled()
        p = ensure_tile(*job)
        done[0] += 1
        if progress and (done[0] % 4 == 0 or done[0] == len(jobs)):
            progress(f"elevation tiles {done[0]}/{len(jobs)}")
        return p

    with ThreadPoolExecutor(20) as ex:
        paths = list(ex.map(get, jobs))
    dst = np.full((grid.h, grid.w), np.nan, np.float32)
    # each tile is warped only into the part of the grid it covers (warping onto the whole grid cost ~50 ms a
    # tile however small the overlap), several at a time
    with ThreadPoolExecutor(8) as ex:
        for res in ex.map(lambda p: _warp_tile(p, grid), paths):
            if res is not None:
                r0, c0, sub = res
                view = dst[r0:r0 + sub.shape[0], c0:c0 + sub.shape[1]]
                ok = ~np.isnan(sub)
                view[ok] = sub[ok]
    np.nan_to_num(dst, copy=False, nan=0.0)
    nfab = sum(1 for j in jobs if j[0] == "fab")
    return dst, f"{level_for(grid.ps)[2]} m" + (" FABDEM" if nfab * 2 > len(jobs) else "")


def _warp_tile(path, grid):
    with rasterio.open(path) as src:
        b = transform_bounds(src.crs, grid.crs, *src.bounds, densify_pts=21)
        c0 = max(int(np.floor((b[0] - grid.x0) / grid.ps)) - 2, 0)
        c1 = min(int(np.ceil((b[2] - grid.x0) / grid.ps)) + 2, grid.w)
        r0 = max(int(np.floor((grid.y1 - b[3]) / grid.ps)) - 2, 0)
        r1 = min(int(np.ceil((grid.y1 - b[1]) / grid.ps)) + 2, grid.h)
        if c1 <= c0 or r1 <= r0:
            return None
        sub = np.full((r1 - r0, c1 - c0), np.nan, np.float32)
        tr = Affine(grid.ps, 0, grid.x0 + c0 * grid.ps, 0, -grid.ps, grid.y1 - r0 * grid.ps)
        reproject(rasterio.band(src, 1), sub, src_transform=src.transform, src_crs=src.crs, dst_transform=tr,
                  dst_crs=grid.crs, dst_nodata=np.nan, init_dest_nodata=False, resampling=Resampling.average,
                  num_threads=1)
    return r0, c0, sub


# ----------------------------------------------------------------------------- FABDEM

class _RangeFile:
    """Just enough of a file over HTTP range requests for zipfile to read a zip's central directory."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers["Content-Length"])

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def tell(self):
        return self.pos

    def seekable(self):
        return True

    def read(self, n=-1):
        end = self.size if n is None or n < 0 else min(self.size, self.pos + n)
        if end <= self.pos:
            return b""
        req = urllib.request.Request(self.url, headers={**UA, "Range": f"bytes={self.pos}-{end - 1}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        self.pos += len(data)
        return data


_zip_cd = {}


def _fab_members(zname):
    """{'N58E026': ZipInfo} of one FABDEM zip, read once from its central directory."""
    with _file_lock("zip:" + zname):
        if zname not in _zip_cd:
            with zipfile.ZipFile(_RangeFile(f"{C.FABDEM_URL}/{zname}")) as zf:
                out = {}
                for zi in zf.infolist():
                    m = re.match(r"(?:.*/)?([NS])(\d{2,3})([EW])(\d{3})_FABDEM", zi.filename)
                    if m:
                        out[f"{m[1]}{int(m[2]):02d}{m[3]}{m[4]}"] = zi
            _zip_cd[zname] = out
    return _zip_cd[zname]


def _get_range(url, a, b):
    with _fab_streams:
        req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={a}-{b - 1}"})
        with urllib.request.urlopen(req, timeout=300) as r:
            data = r.read()
    if len(data) != b - a:
        raise IOError(f"short read {len(data)} of {b - a} bytes from {url}")
    return data


def _download_fab(name, dest):
    """Copy one tile's GeoTIFF out of its 10-degree zip: the member's bytes only, in parallel parts."""
    zname = fab_tiles()[name]
    zi = _fab_members(zname)[name]
    url = f"{C.FABDEM_URL}/{zname}"
    head = _get_range(url, zi.header_offset, zi.header_offset + 30)
    fn_len, ex_len = struct.unpack("<HH", head[26:30])
    a = zi.header_offset + 30 + fn_len + ex_len
    n = zi.compress_size
    step = max(4 << 20, -(-n // 6))
    parts = [(a + o, a + min(n, o + step)) for o in range(0, n, step)]
    with ThreadPoolExecutor(len(parts)) as ex:
        data = b"".join(ex.map(lambda p: _get_range(url, *p), parts))
    if zi.compress_type == zipfile.ZIP_DEFLATED:
        data = zlib.decompress(data, -15)
    elif zi.compress_type != zipfile.ZIP_STORED:
        raise IOError(f"{zname}/{zi.filename}: unsupported zip compression {zi.compress_type}")
    if zlib.crc32(data) != zi.CRC:
        raise IOError(f"{zname}/{zi.filename}: checksum mismatch")
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(dest)


def _ensure_fab(name, f):
    full = C.FABDEM_DIR / f"{name}_FABDEM_V1-2.tif"
    target = full if f == 1 else C.DEM_OVR_DIR / f"fabx{f}" / full.name
    if target.exists():
        return target
    with _file_lock(str(full)):
        if not full.exists():
            full.parent.mkdir(parents=True, exist_ok=True)
            _download_fab(name, full)
    if f == 1:
        return full
    with _file_lock(str(target)):
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(full) as src:
            a = src.read(1, masked=True).astype(np.float32).filled(np.nan)
            tr = src.transform * Affine.scale(f)
            crs = src.crs
        h, w = a.shape[0] // f, a.shape[1] // f
        b = a[:h * f, :w * f].reshape(h, f, w, f)
        ok = ~np.isnan(b)
        n = ok.sum(axis=(1, 3))
        out = np.where(n > 0, np.where(ok, b, 0).sum(axis=(1, 3)) / np.maximum(n, 1), -9999).astype(np.float32)
        tmp = target.with_suffix(".part")
        with rasterio.open(tmp, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32", crs=crs,
                           transform=tr, nodata=-9999, compress="deflate", predictor=3, tiled=True) as dst:
            dst.write(out, 1)
        tmp.replace(target)
    return target
