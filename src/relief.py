"""Shaded-relief poster engine: a DEM plus vector layers in, a styled PNG out.

Lighting is a small ray tracer on the height field (numba):
  - direct sun with soft cast shadows (ray-marched toward the sun),
  - sky light from horizon-based sky-view factor (ambient occlusion),
normalised so flat open ground shows exactly the hypsometric colour.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import rasterio
from numba import njit, prange
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from rasterio import features
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "cache"
FONT = ROOT / "fonts" / "Inter.ttf"


# ----------------------------------------------------------------------------- colour

def hex2rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255


def to_lin(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055).astype(np.float32)


def ramp(values, stops):
    """Hypsometric colours: stops [(value, '#rrggbb'), ...] interpolated in sRGB, returned linear (..., 3)."""
    vs = np.array([s[0] for s in stops], np.float32)
    cs = np.stack([hex2rgb(s[1]) for s in stops])
    out = np.empty(values.shape + (3,), np.float32)
    for k in range(3):
        out[..., k] = np.interp(values, vs, cs[:, k])
    return to_lin(out)


# ----------------------------------------------------------------------------- grid

@dataclass
class Grid:
    x0: float   # left edge (map units)
    y1: float   # top edge
    ps: float   # pixel size (map units)
    w: int
    h: int
    crs: str

    @property
    def transform(self):
        return from_origin(self.x0, self.y1, self.ps, self.ps)

    def scaled(self, f):
        w, h = int(round(self.w * f)), int(round(self.h * f))
        return Grid(self.x0, self.y1, self.ps * self.w / w, w, h, self.crs)

    @classmethod
    def fit(cls, bounds, width, crs):
        ps = (bounds[2] - bounds[0]) / width
        return cls(bounds[0], bounds[3], ps, width, int(math.ceil((bounds[3] - bounds[1]) / ps)), crs)


def load_dem(paths, grid, name=None):
    """DEM (one file or a list of tiles) resampled by area average onto grid; gaps filled with the nearest
    value. Cached as .npy."""
    paths = [paths] if isinstance(paths, (str, Path)) else list(paths)
    CACHE.mkdir(parents=True, exist_ok=True)
    key = CACHE / f"{name or Path(paths[0]).stem}_{grid.w}x{grid.h}_{grid.x0:.0f}_{grid.y1:.0f}_{grid.ps:.2f}.npy"
    if key.exists():
        return np.load(key)
    dst = np.full((grid.h, grid.w), np.nan, np.float32)
    for path in paths:
        with rasterio.open(path) as src:
            reproject(rasterio.band(src, 1), dst, src_transform=src.transform, src_crs=src.crs,
                      src_nodata=src.nodata, dst_transform=grid.transform, dst_crs=grid.crs,
                      dst_nodata=np.nan, init_dest_nodata=False, resampling=Resampling.average, num_threads=4)
    gap = np.isnan(dst)
    if gap.any():
        iy, ix = ndimage.distance_transform_edt(gap, return_distances=False, return_indices=True)
        dst = dst[iy, ix]
    np.save(key, dst)
    return dst


# ----------------------------------------------------------------------------- lighting kernels

@njit(inline="always")
def _bilin(h, y, x):
    H, W = h.shape
    x0 = int(x)
    y0 = int(y)
    if x0 > W - 2:
        x0 = W - 2
    if y0 > H - 2:
        y0 = H - 2
    fx = x - x0
    fy = y - y0
    return ((h[y0, x0] * (1 - fx) + h[y0, x0 + 1] * fx) * (1 - fy)
            + (h[y0 + 1, x0] * (1 - fx) + h[y0 + 1, x0 + 1] * fx) * fy)


@njit(parallel=True, fastmath=True, cache=True)
def sun_visibility(h, ps, az, alt, soft, hmax):
    """Fraction of the sun disc (angular radius `soft`) above the horizon toward the sun, per pixel."""
    H, W = h.shape
    dx = math.sin(az)
    dy = -math.cos(az)
    lo = math.tan(max(alt - soft, 0.002))
    hi = math.tan(alt + soft)
    out = np.empty((H, W), np.float32)
    for r in prange(H):
        for c in range(W):
            h0 = h[r, c]
            best = -1e9
            d = 1.0
            while True:
                x = c + dx * d
                y = r + dy * d
                if x < 0 or y < 0 or x > W - 1 or y > H - 1:
                    break
                t = (_bilin(h, y, x) - h0) / (d * ps)
                if t > best:
                    best = t
                    if best >= hi:
                        break
                if (hmax - h0) / (d * ps) < lo:
                    break
                d += 1.0 if d < 24 else d * 0.04
            ang = math.atan(best)
            v = (alt + soft - ang) / (2 * soft)
            v = 0.0 if v < 0 else (1.0 if v > 1 else v)
            out[r, c] = v * v * (3 - 2 * v)
    return out


@njit(parallel=True, fastmath=True, cache=True)
def sky_view(h, ps, ndir, radius, hmax):
    """Sky-view factor: mean over directions of (1 - sin(horizon angle)), horizon searched to `radius` px."""
    H, W = h.shape
    out = np.empty((H, W), np.float32)
    for r in prange(H):
        for c in range(W):
            h0 = h[r, c]
            jit = ((r * 73856093) ^ (c * 19349663)) % 1000 / 1000.0
            acc = 0.0
            for k in range(ndir):
                a = 2 * math.pi * (k + jit) / ndir
                dx = math.cos(a)
                dy = math.sin(a)
                best = 0.0
                d = 1.0
                while d <= radius:
                    x = c + dx * d
                    y = r + dy * d
                    if x < 0 or y < 0 or x > W - 1 or y > H - 1:
                        break
                    t = (h[int(y + 0.5), int(x + 0.5)] - h0) / (d * ps)
                    if t > best:
                        best = t
                    if (hmax - h0) / (d * ps) <= best:
                        break
                    d = d * 1.22 + 0.5
                acc += 1.0 - best / math.sqrt(1.0 + best * best)
            out[r, c] = acc / ndir
    return out


# ----------------------------------------------------------------------------- style

@dataclass
class Style:
    name: str = "reference"
    # terrain
    exaggeration: float = 10.0
    smooth: float = 0.6            # gaussian sigma (work px) applied to the DEM before lighting
    sun_az: float = 315.0          # degrees clockwise from north
    sun_alt: float = 35.0
    sun_soft: float = 4.0          # sun disc radius, degrees (shadow softness)
    sun: float = 1.0               # direct light strength
    sky: float = 0.28              # sky light strength
    sky_radius_m: float = 3000.0
    sun_tint: str = "#fff6ea"
    sky_tint: str = "#e8eef5"
    palette: list = field(default_factory=list)   # [(metres, '#hex')]
    palette_space: str = "metres"  # 'metres' or 'quantile' (stops in 0..1 of land elevations)
    gamma: float = 1.0             # >1 darkens mid shading
    saturation: float = 1.0
    # page
    background: str = "#242424"
    text: str = "#ffffff"
    subtext: str = "#b8b8b8"
    finetext: str = "#9a9a9a"
    rule: str = "#4a4a4a"
    title: str = "Estonia"
    subtitle: str = ""
    title_size: float = 0.047      # fractions of page width
    subtitle_size: float = 0.0145
    # water and lines
    sea: str | None = "#b2e3f6"
    lake: str = "#b2e3f6"
    river: str = "#9fd8f0"
    river_width: float = 0.00055   # fraction of page width, for the longest rivers
    river_classes: list = field(default_factory=lambda: [(100e3, 1.0), (50e3, 0.75), (0, 0.55)])  # (length >, width)
    streams: bool = False
    coast_rim: float = 0.35        # darker water just off the coast (0 = none)
    border: str | None = "#ffffff"
    border_width: float = 0.0011
    # extras
    slab: float = 0.0              # extruded edge thickness (fraction of page width), 0 = flat
    slab_color: str = "#151515"
    drop_shadow: float = 0.0       # soft shadow under the land (strength 0..1)
    legend: bool = True
    source: str = ""


# ----------------------------------------------------------------------------- terrain

def shade_terrain(dem, grid, st, land_mask=None, log=print):
    """Linear RGB of the lit terrain on `grid`."""
    t0 = time.time()
    h = dem
    if st.smooth > 0:
        h = ndimage.gaussian_filter(h, st.smooth)
    hz = (h * st.exaggeration).astype(np.float32)
    ps = float(grid.ps)
    gy, gx = np.gradient(hz, ps)
    inv = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    az, alt = math.radians(st.sun_az), math.radians(st.sun_alt)
    lx, ly, lz = math.sin(az) * math.cos(alt), math.cos(az) * math.cos(alt), math.sin(alt)
    lam = np.clip((-gx * lx + gy * ly + lz) * inv, 0, None)
    del gx, gy
    hmax = float(hz.max())
    vis = sun_visibility(hz, ps, az, alt, math.radians(st.sun_soft), hmax)
    log(f"    shadows {time.time() - t0:.1f}s")
    sky = sky_view(hz, ps, 16, st.sky_radius_m / ps, hmax)
    log(f"    sky view {time.time() - t0:.1f}s")
    flat = st.sun * math.sin(alt) + st.sky
    direct = (st.sun / flat) * lam * vis
    ambient = (st.sky / flat) * sky * (0.5 + 0.5 * inv)
    del lam, vis, sky, inv

    if st.palette_space == "quantile":
        vals = h[land_mask > 0.5] if land_mask is not None else h.ravel()
        qs = np.quantile(vals, [s[0] for s in st.palette])
        stops = [(float(q), c) for q, (_, c) in zip(qs, st.palette)]
    else:
        stops = st.palette
    albedo = ramp(h, stops)
    if st.saturation != 1.0:
        lum = albedo @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        albedo = np.clip(lum[..., None] + (albedo - lum[..., None]) * st.saturation, 0, None)
    sun_c, sky_c = to_lin(hex2rgb(st.sun_tint)), to_lin(hex2rgb(st.sky_tint))
    light = direct[..., None] * sun_c + ambient[..., None] * sky_c
    if st.gamma != 1.0:
        light = np.power(light, st.gamma)
    rgb = albedo * light
    # soft shoulder for highlights above 0.8
    k = 0.8
    over = rgb > k
    rgb[over] = k + (1 - k) * np.tanh((rgb[over] - k) / (1 - k))
    log(f"    terrain {time.time() - t0:.1f}s")
    return rgb, stops


# ----------------------------------------------------------------------------- vector rasterising

def poly_alpha(geom, grid, ss=3):
    """Anti-aliased coverage (0..1 float32) of a polygon geometry on grid."""
    if geom is None or geom.is_empty:
        return np.zeros((grid.h, grid.w), np.float32)
    g = grid.scaled(ss)
    m = features.rasterize([(geom, 255)], out_shape=(g.h, g.w), transform=g.transform, fill=0, dtype=np.uint8)
    im = Image.fromarray(m).resize((grid.w, grid.h), Image.Resampling.BOX)
    return np.asarray(im, np.float32) / 255


def _lines(geom):
    if geom is None or geom.is_empty:
        return
    t = geom.geom_type
    if t == "LineString":
        yield geom
    elif t in ("MultiLineString", "GeometryCollection"):
        for g in geom.geoms:
            yield from _lines(g)
    elif t in ("Polygon", "MultiPolygon"):
        yield from _lines(geom.boundary)


def line_alpha(items, grid, ss=3):
    """items: [(geometry, width_px)] -> anti-aliased coverage on grid."""
    g = grid.scaled(ss)
    im = Image.new("L", (g.w, g.h), 0)
    dr = ImageDraw.Draw(im)
    for geom, width in items:
        wpx = max(1, int(round(width * ss)))
        for ln in _lines(geom.simplify(grid.ps * 0.3)):
            xy = np.asarray(ln.coords)[:, :2]
            px = (xy[:, 0] - g.x0) / g.ps
            py = (g.y1 - xy[:, 1]) / g.ps
            pts = list(zip(px.tolist(), py.tolist()))
            if len(pts) >= 2:
                dr.line(pts, fill=255, width=wpx, joint="curve")
                r = wpx / 2
                for x, y in (pts[0], pts[-1]):
                    dr.ellipse((x - r, y - r, x + r, y + r), fill=255)
    im = im.resize((grid.w, grid.h), Image.Resampling.BOX)
    return np.asarray(im, np.float32) / 255


def over(base, color_lin, alpha):
    a = alpha[..., None]
    return base * (1 - a) + np.asarray(color_lin, np.float32) * a


# ----------------------------------------------------------------------------- text

def font(size, weight=400):
    f = ImageFont.truetype(str(FONT), max(6, int(round(size))))
    try:
        f.set_variation_by_axes([32 if size >= 32 else 14, weight])
    except Exception:
        pass
    return f


# ----------------------------------------------------------------------------- page

def render(st, dem_path, layers, out_path, page_w=4800, work_ss=1.5, dem_name=None, log=print):
    """Render one poster. layers: dict with crs, land, sea, lakes, borders, rivers [(geom, kind, length)],
    names, territory."""
    t0 = time.time()
    W = page_w
    margin = 0.045 * W
    top = (0.165 + 0.021 * max(0, st.subtitle.count("\n") - 1)) * W
    bottom = 0.11 * W
    bounds = layers["territory"].bounds if st.sea else layers["land"].bounds
    pad = 0.01 * (bounds[2] - bounds[0])
    bounds = (bounds[0] - pad, bounds[1] - pad, bounds[2] + pad, bounds[3] + pad)
    map_w = int(W - 2 * margin)
    grid = Grid.fit(bounds, map_w, layers["crs"])
    H = int(top + grid.h + bottom)
    log(f"{st.name}: page {W}x{H}, map {grid.w}x{grid.h} @ {grid.ps:.0f} m/px")

    # terrain on a finer work grid, then downsampled
    work = grid.scaled(work_ss)
    dem = load_dem(dem_path, work, dem_name)
    land_w = poly_alpha(layers["land"], work, ss=1) if st.palette_space == "quantile" else None
    rgb_w, stops = shade_terrain(dem, work, st, land_w, log=log)
    del dem
    rgb = np.stack([np.asarray(Image.fromarray(rgb_w[..., k]).resize((grid.w, grid.h), Image.Resampling.LANCZOS))
                    for k in range(3)], -1)
    del rgb_w

    land = poly_alpha(layers["land"], grid)
    bg = to_lin(hex2rgb(st.background))
    img = np.empty((grid.h, grid.w, 3), np.float32)
    img[:] = bg

    if st.drop_shadow > 0:
        sh = Image.fromarray((land * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.006 * W))
        sh = np.asarray(sh, np.float32) / 255
        off = int(0.004 * W)
        sh = np.roll(np.roll(sh, off, 0), off // 2, 1)
        img = img * (1 - st.drop_shadow * sh[..., None])

    if st.sea:
        sea = poly_alpha(layers["sea"], grid)
        img = over(img, to_lin(hex2rgb(st.sea)), sea)
        if st.coast_rim > 0:
            rim = Image.fromarray((land * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.0012 * W))
            rim = np.asarray(rim, np.float32) / 255 * sea * (1 - land)
            img = img * (1 - st.coast_rim * 0.5 * rim[..., None]) + to_lin(hex2rgb("#2f7f86")) * (st.coast_rim * 0.5 * rim[..., None])

    if st.slab > 0:
        # extruded edge, only where it falls on the background (no dark walls on the coast or islets)
        n = max(1, int(st.slab * W))
        slab_c = to_lin(hex2rgb(st.slab_color))
        dry = (1 - sea) if st.sea else 1.0
        for k in range(n, 0, -1):
            a = np.roll(land, k, 0)
            a[:k] = 0
            img = over(img, slab_c * (0.9 + 0.25 * (n - k) / n), a * dry)

    img = img * (1 - land[..., None]) + rgb * land[..., None]

    lakes = poly_alpha(layers["lakes"], grid)
    img = over(img, to_lin(hex2rgb(st.lake)), lakes)

    rw = st.river_width * W
    items = []
    for g, kind, length in layers["rivers"]:
        if kind == "river" or (st.streams and kind in ("stream", "canal")):
            f = next(w for lim, w in st.river_classes if length > lim) if kind == "river" else 0.4
            items.append((g, rw * f))
    if items:
        img = over(img, to_lin(hex2rgb(st.river)), line_alpha(items, grid) * land)

    if st.border:
        b = line_alpha([(layers["borders"], st.border_width * W)], grid)
        img = over(img, to_lin(hex2rgb(st.border)), b)

    # page
    page = Image.new("RGB", (W, H), st.background)
    page.paste(Image.fromarray((to_srgb(img) * 255 + 0.5).astype(np.uint8)), (int(margin), int(top)))
    dr = ImageDraw.Draw(page)
    cx = W / 2
    dr.text((cx, 0.085 * W), st.title, font=font(st.title_size * W, 700), fill=st.text, anchor="ms")
    if st.subtitle:
        lines = st.subtitle.split("\n")
        y = 0.085 * W + 0.03 * W
        for ln in lines:
            dr.text((cx, y), ln, font=font(st.subtitle_size * W, 300), fill=st.subtext, anchor="ms")
            y += st.subtitle_size * W * 1.45

    yb = H - 0.03 * W
    x0 = margin
    if st.legend:
        bar_w, bar_h = 0.16 * W, 0.0045 * W
        by = yb - 0.052 * W
        vmax = stops[-1][0]
        vals = np.linspace(stops[0][0], vmax, int(bar_w))
        bar = (to_srgb(ramp(vals, stops)) * 255).astype(np.uint8)
        bar = Image.fromarray(np.repeat(bar[None], int(bar_h), 0))
        page.paste(bar, (int(x0), int(by)))
        fs = font(0.0062 * W, 400)
        top_m = int(round(float(layers.get("max_elev", vmax))))
        span = vmax - stops[0][0]
        step = next(m * 10 ** e for e in range(0, 6) for m in (1, 2, 2.5, 5) if span / (m * 10 ** e) <= 3.5)
        for v in np.arange(0, vmax * 0.86, step):
            px = x0 + bar_w * (v - stops[0][0]) / span
            dr.line([(px, by + bar_h), (px, by + bar_h + 0.003 * W)], fill=st.finetext, width=max(1, W // 2400))
            dr.text((px, by + bar_h + 0.0105 * W), f"{v:g}", font=fs, fill=st.finetext, anchor="ms")
        dr.text((x0 + bar_w, by + bar_h + 0.0105 * W), f"{top_m} m", font=fs, fill=st.finetext, anchor="rs")
        dr.text((x0, by - 0.006 * W), "Elevation", font=fs, fill=st.finetext, anchor="ls")
        # scale bar
        sx = x0 + bar_w + 0.04 * W
        want = 0.11 * grid.w * grid.ps / 1000
        km = max(k for k in (5, 10, 20, 25, 50, 100, 200, 250, 500) if k <= max(5, want))
        L = km * 1000 / grid.ps
        dr.line([(sx, by + bar_h / 2), (sx + L, by + bar_h / 2)], fill=st.finetext, width=max(1, W // 1600))
        for t in (0, 0.5, 1):
            dr.line([(sx + L * t, by - 0.002 * W), (sx + L * t, by + bar_h + 0.002 * W)], fill=st.finetext,
                    width=max(1, W // 2400))
            dr.text((sx + L * t, by + bar_h + 0.0105 * W), f"{km * t:g}", font=fs, fill=st.finetext, anchor="ms")
        dr.text((sx + L + 0.006 * W, by + bar_h + 0.0105 * W), "km", font=fs, fill=st.finetext, anchor="ls")

    if st.source:
        dr.line([(x0, yb - 0.012 * W), (x0 + 0.16 * W, yb - 0.012 * W)], fill=st.rule, width=max(1, W // 2400))
        fs = font(0.0048 * W, 400)
        y = yb - 0.004 * W
        for ln in st.source.split("\n"):
            dr.text((x0, y), ln, font=fs, fill=st.finetext, anchor="ls")
            y += 0.0068 * W

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    page.save(out_path, optimize=False)
    log(f"  -> {out_path.name} in {time.time() - t0:.0f}s")
    return out_path
