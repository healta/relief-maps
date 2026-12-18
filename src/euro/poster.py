"""Europe poster renderer: a selection (presets and drawn shapes) + settings -> a page, a crop of it, or an overview.

The map is rendered in windows of the page. Each window rasterises the selected shapes, the land, lakes, rivers
and borders at page resolution (anti-aliased), so the selection never needs slow polygon unions, and a preview
crop is exactly a piece of the final poster. Whole-selection facts (elevation range, sea band, drop shadow) come
from a coarse "context" grid over the whole map frame.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pyogrio
import shapely
from PIL import Image, ImageDraw
from pyproj import Transformer
from rasterio import features
from rasterio.warp import transform_bounds
from scipy import ndimage
from shapely.geometry import box, shape

import relief as R
from . import catalog, config as C, dem
from . import settings as S
from .settings import CONTROLS, PALETTES, merged

OVERVIEW_W = 1000
TILE = 1024
CLIP_PREFIX = ("hist:", "cshapes:", "ne:")
_numba = threading.Lock()      # numba's default threading layer is not safe for concurrent parallel calls


# ----------------------------------------------------------------------------- small helpers

class LRU:
    """Thread-safe memo with a size limit; concurrent requests for one key compute it once."""

    def __init__(self, n):
        self.n, self.d, self.lock, self.klocks = n, OrderedDict(), threading.Lock(), {}

    def get(self, key, fn, use=True):
        with self.lock:
            if key in self.d:
                self.d.move_to_end(key)
                return self.d[key]
            if not use:
                kl = None
            else:
                kl = self.klocks.setdefault(key, threading.Lock())
        if kl is None:
            return fn()
        with kl:
            with self.lock:
                if key in self.d:
                    return self.d[key]
            v = fn()
            with self.lock:
                self.d[key] = v
                while len(self.d) > self.n:
                    self.d.popitem(last=False)
                self.klocks.pop(key, None)
        return v

    def clear(self):
        with self.lock:
            self.d.clear()


_geo, _ctx, _demc, _demw, _light, _rgb, _vec, _data, _cities = (LRU(n) for n in (64, 10, 8, 6, 6, 6, 60, 32, 8))


def lin(h):
    return R.to_lin(R.hex2rgb(h))


def tol_bucket(t):
    return float(2 ** math.floor(math.log2(max(t, 0.5))))


def gkey(g):
    return (round(g.x0, 2), round(g.y1, 2), round(g.ps, 5), g.w, g.h, g.crs)


def subgrid(g, x, y, w, h):
    return R.Grid(g.x0 + x * g.ps, g.y1 - y * g.ps, g.ps, int(w), int(h), g.crs)


def grect(g):
    return (g.x0, g.y1 - g.h * g.ps, g.x0 + g.w * g.ps, g.y1)


@lru_cache(16)
def _transformer(crs, inverse=False):
    return (Transformer.from_crs(crs, "EPSG:4326", always_xy=True) if inverse
            else Transformer.from_crs("EPSG:4326", crs, always_xy=True))


def project(geom, crs, tol_m=0.0):
    """EPSG:4326 geometry -> crs, simplified first to about tol_m metres."""
    if geom is None or (not isinstance(geom, np.ndarray) and geom.is_empty):
        return geom
    if tol_m > 0:
        geom = shapely.simplify(geom, tol_m / 111320 * 0.6, preserve_topology=False)
    T = _transformer(crs)
    return shapely.transform(geom, lambda xy: np.column_stack(T.transform(xy[:, 0], xy[:, 1])))


def lonlat_box(g, pad_deg=0.0):
    b = transform_bounds(g.crs, "EPSG:4326", *grect(g), densify_pts=41)
    return (max(b[0] - pad_deg, -180), max(b[1] - pad_deg, -89), min(b[2] + pad_deg, 180), min(b[3] + pad_deg, 89))


def _in_rect(bounds, rect):
    return ((bounds[:, 0] <= rect[2]) & (bounds[:, 2] >= rect[0]) & (bounds[:, 1] <= rect[3]) & (bounds[:, 3] >= rect[1]))


def cov(geoms, g, ss=3):
    """Anti-aliased coverage (0..1) of polygon geometries on grid g."""
    rect = grect(g)
    gs = [x for x in geoms if x is not None and not x.is_empty]
    if gs:
        arr = np.array(gs, dtype=object)
        arr = arr[_in_rect(shapely.bounds(arr), rect)]
        pad = 2 * g.ps
        gs = [x for x in shapely.clip_by_rect(arr, rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad)
              if not x.is_empty]
    if not gs:
        return np.zeros((g.h, g.w), np.float32)
    gg = g.scaled(ss)
    m = features.rasterize(((x, 255) for x in gs), out_shape=(gg.h, gg.w), transform=gg.transform, fill=0,
                           dtype=np.uint8)
    if ss == 1:
        return m.astype(np.float32) / 255
    return np.asarray(Image.fromarray(m).resize((g.w, g.h), Image.Resampling.BOX), np.float32) / 255


def draw_lines(items, g, ss=3):
    """items: [(coords Nx2 in map units, width_px, alpha)] -> anti-aliased coverage on g (later items on top)."""
    gg = g.scaled(ss)
    im = Image.new("L", (gg.w, gg.h), 0)
    dr = ImageDraw.Draw(im)
    for xy, w, a in items:
        wpx, fill = w * ss, a
        if wpx < 1:
            fill, wpx = fill * wpx, 1
        f = int(round(255 * min(1.0, fill)))
        if f <= 0 or len(xy) < 2:
            continue
        wi = max(1, int(round(wpx)))
        px = (xy[:, 0] - gg.x0) / gg.ps
        py = (gg.y1 - xy[:, 1]) / gg.ps
        pts = list(zip(px.tolist(), py.tolist()))
        dr.line(pts, fill=f, width=wi, joint="curve" if wi > 2 else None)
        if wi > 2:
            r = wi / 2
            for x, y in (pts[0], pts[-1]):
                dr.ellipse((x - r, y - r, x + r, y + r), fill=f)
    return np.asarray(im.resize((g.w, g.h), Image.Resampling.BOX), np.float32) / 255


def lines_in(lines, bounds, rect):
    """Clip an array of LineStrings to rect: [(coords, source index)]."""
    if lines is None or not len(lines):
        return []
    idx = np.nonzero(_in_rect(bounds, rect))[0]
    if not len(idx):
        return []
    clipped = shapely.clip_by_rect(lines[idx], *rect)
    parts, pi = shapely.get_parts(clipped, return_index=True)
    out = []
    for p, i in zip(parts, pi):
        c = shapely.get_coordinates(p)
        if len(c) >= 2:
            out.append((c, idx[i]))
    return out


def boundary_lines(geoms):
    """Polygon geometries -> (array of LineStrings, bounds)."""
    gs = [g for g in geoms if g is not None and not g.is_empty]
    if not gs:
        return np.array([], dtype=object), np.zeros((0, 4))
    b = shapely.boundary(np.array(gs, dtype=object))
    parts = shapely.get_parts(shapely.get_parts(b))
    parts = parts[~shapely.is_empty(parts)]
    return parts, shapely.bounds(parts)


def sample(arr, cg, g, dx=0.0, dy=0.0):
    """Bilinear sample of a coarse-grid array at g's pixel centres shifted by (-dx, +dy) metres."""
    def axis(n, c):
        c = np.clip(c, 0, n - 1)
        i0 = np.minimum(np.floor(c).astype(np.int64), max(n - 2, 0))
        return i0, np.minimum(i0 + 1, n - 1), (c - i0).astype(np.float32)

    xs = (g.x0 + (np.arange(g.w) + 0.5) * g.ps - dx - cg.x0) / cg.ps - 0.5
    ys = (cg.y1 - (g.y1 - (np.arange(g.h) + 0.5) * g.ps + dy)) / cg.ps - 0.5
    y0, y1, fy = axis(arr.shape[0], ys)
    x0, x1, fx = axis(arr.shape[1], xs)
    a = arr[y0] * (1 - fy)[:, None] + arr[y1] * fy[:, None]
    return a[:, x0] * (1 - fx) + a[:, x1] * fx


def over(base, color, alpha):
    a = alpha[..., None]
    return base * (1 - a) + np.asarray(color, np.float32) * a


def sortkey(s):
    return unicodedata.normalize("NFKD", s.translate(catalog._SPECIAL)).casefold()


# ----------------------------------------------------------------------------- land

@lru_cache(1)
def land_index():
    """iso -> {path, europe, simple (coarse WKB for overlap tests)}; built once into data/europe/index."""
    p = C.INDEX_DIR / "land_simple.gpkg"
    if not p.exists():
        import geopandas as gpd
        rows = []
        for f in sorted(C.GADM_DIR.glob("gadm41_*.gpkg")) + sorted((C.GADM_DIR / "context").glob("gadm41_*.gpkg")):
            g = shapely.union_all(pyogrio.read_dataframe(f, layer="ADM_ADM_0", columns=[]).geometry.values)
            rows.append((f.stem.split("_")[1], str(f), f.parent == C.GADM_DIR, shapely.simplify(g, 0.02).buffer(0.03)))
        gdf = gpd.GeoDataFrame({"iso": [r[0] for r in rows], "path": [r[1] for r in rows],
                                "europe": [r[2] for r in rows]}, geometry=[r[3] for r in rows], crs="EPSG:4326")
        pyogrio.write_dataframe(gdf, p, layer="land")
    df = pyogrio.read_dataframe(p, layer="land")
    return {r.iso: {"path": r.path, "europe": bool(r.europe), "simple": r.geometry} for r in df.itertuples()}


def land_isos(lonlat):
    b = box(*lonlat)
    return sorted(iso for iso, v in land_index().items() if v["simple"].intersects(b))


@lru_cache(24)
def _country(iso):
    v = land_index()[iso]
    if v["europe"]:
        return catalog.geometry(f"gadm:{iso}")
    return shapely.union_all(pyogrio.read_dataframe(v["path"], layer="ADM_ADM_0", columns=[]).geometry.values)


def land_geoms(isos, lonlat, crs, tol):
    """Countries clipped to a lon/lat box, projected."""
    lb = tuple(round(v, 2) for v in lonlat)
    out = []
    for iso in isos:
        out.append(_geo.get(("land", iso, lb, crs, tol),
                            lambda iso=iso: project(shapely.clip_by_rect(_country(iso), *lb), crs, tol)))
    return out


# ----------------------------------------------------------------------------- selection

@dataclass
class Part:
    key: tuple
    fn: object
    op: str
    clip: bool
    name: str
    native: str = ""


def _group_parts(e, op):
    out = []
    for mop, gid in e["members"]:
        me = catalog.entry(gid)
        if me is None:
            continue
        o = ("sub" if mop == "sub" else "add") if op == "add" else ("sub" if mop == "add" else None)
        if o:
            out.append(Part(("item", gid), lambda gid=gid: catalog.geometry(gid), o, False, me["name"], me.get("native", "")))
    return out


def sel_parts(sel):
    """Selection JSON -> (parts, top-level entries of added items, lon/lat bbox of the added items)."""
    parts, tops, bbs = [], [], []
    for it in sel.get("items", []):
        e = catalog.entry(it["id"])
        if e is None:
            continue
        op = it.get("op", "add")
        if op == "add":
            tops.append(e)
            bbs.append(e["bbox"])
        if e["id"].startswith("group:"):
            parts += _group_parts(e, op)
        else:
            parts.append(Part(("item", e["id"]), lambda id_=e["id"]: catalog.geometry(id_), op,
                              e["id"].startswith(CLIP_PREFIX), e["name"], e.get("native", "")))
    for d in sel.get("drawn", []):
        gj = d["geometry"]
        h = hashlib.md5(json.dumps(gj, sort_keys=True).encode()).hexdigest()[:12]
        g = shape(gj)
        op = d.get("op", "add")
        name = d.get("name") or "Custom area"
        parts.append(Part(("drawn", h), lambda g=g: shapely.segmentize(g, 0.05), op, True, name))
        if op == "add":
            tops.append({"id": "drawn:" + h, "name": name})
            bbs.append(list(g.bounds))
    if not bbs:
        raise ValueError("Nothing selected: add a preset or draw a shape.")
    bb = np.array(bbs)
    return parts, tops, (bb[:, 0].min(), bb[:, 1].min(), bb[:, 2].max(), bb[:, 3].max())


def selection_cov(parts, crs, g, tol, land, clip, ss=3):
    plain, clipped, subs = [], [], []
    for p in parts:
        geom = _geo.get((p.key, crs, tol), lambda p=p: project(p.fn(), crs, tol))
        (subs if p.op == "sub" else clipped if (p.clip and clip) else plain).append(geom)
    a = cov(plain, g, ss)
    if clipped:
        a = np.maximum(a, np.minimum(cov(clipped, g, ss), land))
    if subs:
        a *= 1 - cov(subs, g, ss)
    return a


def islands(parts, crs, cg, tol, land_c, sel_c, clip, dist):
    """Coarse mask of whole land masses (islands) lying entirely within `dist` of a clipped (historical or
    drawn) shape; None if there are none."""
    cl = [p for p in parts if p.op == "add" and p.clip]
    if not clip or not cl or dist <= 0:
        return None
    geoms = [_geo.get((p.key, crs, tol, "buf", dist), lambda p=p: shapely.buffer(
        _geo.get((p.key, crs, tol), lambda: project(p.fn(), crs, tol)), dist)) for p in cl]
    buf = cov(geoms, cg, 1) > 0.5
    lab, n = ndimage.label(land_c > 0.5)
    if n == 0:
        return None
    outside = ndimage.maximum(~buf, lab, index=np.arange(1, n + 1))
    ids = np.arange(1, n + 1)[~outside.astype(bool)]     # whole land masses inside the buffer, even if partly selected
    if not len(ids):
        return None
    isl = np.isin(lab, ids)
    other = (land_c > 0.5) & ~isl
    return (ndimage.binary_dilation(isl, iterations=2) & ~other).astype(np.float32)


def make_crs(projection, bb):
    lon0, lat0, lon1, lat1 = bb
    cx, cy = round((lon0 + lon1) / 2, 2), round((lat0 + lat1) / 2, 2)
    if projection == "europe":
        return "EPSG:3035"
    if projection == "conformal":
        a, b = lat0 + (lat1 - lat0) / 6, lat1 - (lat1 - lat0) / 6
        if abs(b - a) < 0.5:
            a, b = cy - 0.5, cy + 0.5
        return f"+proj=lcc +lat_1={a:.2f} +lat_2={b:.2f} +lat_0={cy} +lon_0={cx} +ellps=GRS80 +units=m +no_defs"
    return f"+proj=laea +lat_0={cy} +lon_0={cx} +ellps=GRS80 +units=m +no_defs"


def sea_band(sel, land, cps, band_m):
    """Water within band_m of the selection and closer to it than to other land (a median line), with the
    outer edge rounded (a morphological closing), so islands do not each make a bubble."""
    sb = sel > 0.5
    if not sb.any():
        return np.zeros(sel.shape, np.float32)
    d_sel = ndimage.distance_transform_edt(~sb) * cps
    m = d_sel <= band_m
    r = 0.8 * band_m
    if r > 2 * cps:
        grown = ndimage.distance_transform_edt(~m) * cps <= r
        m = ndimage.distance_transform_edt(grown) * cps > r
        m |= d_sel <= band_m * 0.5
    other = (land > 0.5) & ~sb
    if other.any():       # only sizeable neighbouring land draws a median line, not stray unselected islets
        lab, n = ndimage.label(other)
        size = ndimage.sum(other, lab, index=np.arange(1, n + 1)) * (cps / 1000) ** 2
        big = np.isin(lab, np.arange(1, n + 1)[size >= 1500])
        if big.any():
            m &= d_sel <= ndimage.distance_transform_edt(~big) * cps
    return ndimage.gaussian_filter(m.astype(np.float32), 1.0)


# ----------------------------------------------------------------------------- titles

_children = None


def children_of(gid):
    """GADM ids one level below gid ('BGR' -> its oblasts)."""
    global _children
    if _children is None:
        d = {}
        for e in catalog.catalog() + catalog.catalog_l3():
            i = e["id"]
            if i.startswith("gadm:") and "." in i:
                base, ver = i[5:].rsplit("_", 1)
                pb = base.rsplit(".", 1)[0]
                d.setdefault(pb + "_" + ver if "." in pb else pb, []).append(e)
        _children = d
    return _children.get(gid, [])


def auto_title(tops):
    names = [e["name"] for e in tops if not e["id"].startswith("drawn:")] or ["Custom Area"]
    if len(names) == 1:
        return names[0]
    if len(names) <= 3:
        return ", ".join(names[:-1]) + " and " + names[-1]
    return "Selected Lands"


def subtitle_names(tops, mode):
    label = lambda e: e.get("native") or e["name"]
    if mode == "none" or not tops:
        return []
    if mode == "auto":
        if len(tops) > 1:
            mode = "items"
        elif tops[0]["id"].startswith("group:"):
            mode = "members"
        elif tops[0]["id"].startswith("gadm:"):
            mode = "regions"
        else:
            return []
    if mode == "items":
        names = [label(e) for e in tops]
    elif mode == "members":
        names = [label(catalog.entry(g)) for e in tops for op, g in e.get("members", []) if op == "add" and catalog.entry(g)]
    else:   # regions
        names = []
        for e in tops:
            ids = [g for op, g in e.get("members", []) if op == "add"] if e["id"].startswith("group:") else [e["id"]]
            for i in ids:
                if i.startswith("gadm:"):
                    names += [label(c) for c in children_of(i[5:])
                              if not c.get("sub", "").lower().startswith(("water body", "lake"))]
        if len(names) > 120:
            names = []
    return sorted(dict.fromkeys(names), key=sortkey)


def balance(names, fnt, maxw):
    if not names:
        return []
    total = fnt.getlength(", ".join(names))
    n = max(1, math.ceil(total / maxw))
    target = total / n
    lines, cur = [], []
    for nm in names:
        if cur and fnt.getlength(", ".join(cur + [nm])) > target * 1.06 and len(lines) < n - 1:
            lines.append(", ".join(cur) + ",")
            cur = [nm]
        else:
            cur.append(nm)
    lines.append(", ".join(cur))
    return lines


# ----------------------------------------------------------------------------- context

@dataclass
class Ctx:
    key: str
    sel_key: str
    W: int
    H: int
    crs: str
    frame: R.Grid
    fx: int
    fy: int
    ss: float
    parts: list
    tops: list
    isos: list
    lonlat: tuple
    coarse: R.Grid
    dem_c: np.ndarray
    sel_c: np.ndarray
    land_c: np.ndarray
    sea_c: np.ndarray
    island_c: object
    shadow_c: np.ndarray
    dem_level: str
    stats: dict
    title: str
    sub_lines: list
    y_title: float
    y_sub: list
    ts: float
    sbs: float
    yb: float
    footer: bool
    used: set = field(default_factory=set)

    def ex(self, s, ps_w=None):
        e = float(s["exaggeration"]) * (self.stats["boost"] if s["auto_exaggeration"] else 1.0)
        if ps_w:
            e *= max(1.0, ps_w / self.stats["ps_ref"]) ** 0.5
        return e

    def stops(self, s):
        st = s.get("palette_stops") or PALETTES.get(s["palette"]) or PALETTES["reference"]
        st = sorted(([float(f), c] for f, c in st), key=lambda x: x[0])
        mode = s["palette_mode"]
        if mode == "quantile":
            q = self.stats["quantiles"]
            vals = [float(np.interp(f * 100, np.arange(101), q)) for f, _ in st]
            for i in range(1, len(vals)):
                vals[i] = max(vals[i], vals[i - 1] + 0.01)
            return [(v, c) for v, (_, c) in zip(vals, st)]
        top = float(s["palette_top_m"]) if mode == "absolute" else max(self.stats["hmax"], 20.0)
        return [(f * top, c) for f, c in st]

    def to_page(self, lon, lat):
        x, y = _transformer(self.crs).transform(lon, lat)
        return (self.fx + (np.asarray(x) - self.frame.x0) / self.frame.ps,
                self.fy + (self.frame.y1 - np.asarray(y)) / self.frame.ps)

    def to_lonlat(self, px, py):
        x = self.frame.x0 + (np.asarray(px, float) - self.fx) * self.frame.ps
        y = self.frame.y1 - (np.asarray(py, float) - self.fy) * self.frame.ps
        return _transformer(self.crs, True).transform(x, y)


CTX_KEYS = ["page_width", "page_aspect", "margin", "projection", "title", "subtitle", "subtitle_auto", "title_size",
            "subtitle_size", "legend", "scalebar", "credits", "supersample", "sea", "sea_band_km", "clip_to_land",
            "island_km"]


def get_ctx(sel, s, progress=None, stats_from=None):
    sk = hashlib.md5(json.dumps(sel, sort_keys=True).encode()).hexdigest()
    key = hashlib.md5(json.dumps([sk, {k: s.get(k) for k in CTX_KEYS},
                                  stats_from.key if stats_from else None], sort_keys=True).encode()).hexdigest()
    return _ctx.get(key, lambda: build_ctx(key, sk, sel, s, progress or (lambda *a: None), stats_from))


def build_ctx(key, sk, sel, s, log, stats_from):
    t0 = time.time()
    parts, tops, bb = sel_parts(sel)
    crs = make_crs(s["projection"], bb)
    W = int(s["page_width"])
    clip = bool(s["clip_to_land"])
    band = float(s["sea_band_km"]) * 1000 if s["sea"] == "band" else 0.0
    used = {"dem", "gadm"}
    for p in parts:
        k = str(p.key[1])
        used |= {"cshapes"} if k.startswith("cshapes:") else {"historical"} if k.startswith("hist:") else \
            {"ne"} if k.startswith("ne:") else set()

    # pass 1: tight bounds of the selection (and its sea band) from a coarse raster
    log("measuring the selection")
    b0 = transform_bounds("EPSG:4326", crs, *bb, densify_pts=41)
    span0 = max(b0[2] - b0[0], b0[3] - b0[1])
    ext = (b0[0] - band - 0.02 * span0, b0[1] - band - 0.02 * span0, b0[2] + band + 0.02 * span0, b0[3] + band + 0.02 * span0)
    cps1 = max(ext[2] - ext[0], ext[3] - ext[1]) / 700
    g1 = R.Grid(ext[0], ext[3], cps1, math.ceil((ext[2] - ext[0]) / cps1), math.ceil((ext[3] - ext[1]) / cps1), crs)
    ll1 = lonlat_box(g1, 0.3)
    isos1 = land_isos(ll1)
    tol1 = tol_bucket(cps1 / 2)
    land1 = cov(land_geoms(isos1, ll1, crs, tol1), g1, 2)
    sel1 = selection_cov(parts, crs, g1, tol1, land1, clip, 2)
    m = sel1 > 0.05
    if band > 0:
        m |= sea_band(sel1, land1, cps1, band) * (1 - land1) > 0.5
    if not m.any():
        raise ValueError("The selection is empty here (is it all sea, or subtracted away?)")
    rows, cols = np.nonzero(m.any(1))[0], np.nonzero(m.any(0))[0]
    bx0, bx1 = g1.x0 + (cols[0] - 1) * cps1, g1.x0 + (cols[-1] + 2) * cps1
    by1, by0 = g1.y1 - (rows[0] - 1) * cps1, g1.y1 - (rows[-1] + 2) * cps1
    pad = 0.01 * max(bx1 - bx0, by1 - by0)
    bx0, by0, bx1, by1 = bx0 - pad, by0 - pad, bx1 + pad, by1 + pad
    bw, bh = bx1 - bx0, by1 - by0

    # page layout
    title = (s["title"] or "").strip() or auto_title(tops)
    ts, sbs = float(s["title_size"]) / 100 * W, float(s["subtitle_size"]) / 100 * W
    if (s["subtitle"] or "").strip():
        sub_lines = [ln.strip() for ln in s["subtitle"].split("\n") if ln.strip()]
    else:
        sub_lines = balance(subtitle_names(tops, s["subtitle_auto"]), R.font(sbs, 300), 0.84 * W) if sbs > 0 else []
    if len(sub_lines) > 8:
        sub_lines = sub_lines[:8]
        sub_lines[-1] = sub_lines[-1].rstrip(",") + " …"
    margin = float(s["margin"]) / 100 * W
    top_pad = max(margin, 0.02 * W)
    y_title, y_sub, cursor = None, [], None
    if title and ts > 0:
        y_title = top_pad + 0.85 * ts
        cursor = y_title
    if sub_lines and sbs > 0:
        y = (y_title + 0.64 * ts) if y_title else top_pad + 1.2 * sbs
        for _ in sub_lines:
            y_sub.append(y)
            y += 1.45 * sbs
        cursor = y_sub[-1]
    map_top = cursor + max(0.025 * W, 2 * sbs, 0.5 * ts) if cursor else margin
    footer = bool(s["legend"] or s["scalebar"] or s["credits"])
    foot_pad = max(0.03 * W, 0.6 * margin)
    bottom = foot_pad + 0.08 * W if footer else margin
    fw = int(round(W - 2 * margin))
    if s["page_aspect"] == "auto":
        ps = bw / fw
        fh = int(math.ceil(bh / ps))
        H = int(round(map_top + fh + bottom))
        x0, y1 = bx0, by1
    else:
        H = int(round(W / float(s["page_aspect"])))
        fh = int(H - map_top - bottom)
        if fh < 40:
            raise ValueError("The page is too short for the title and footer at this shape.")
        ps = max(bw / fw, bh / fh)
        x0, y1 = (bx0 + bx1) / 2 - fw * ps / 2, (by0 + by1) / 2 + fh * ps / 2
    if fw * fh > 1.2e9:
        raise ValueError("The image would be too large.")
    frame = R.Grid(x0, y1, ps, fw, fh, crs)

    # pass 2: coarse context grid over the frame
    cps = max(ps, max(fw, fh) * ps / 1400)
    cg = R.Grid(x0, y1, cps, max(2, math.ceil(fw * ps / cps)), max(2, math.ceil(fh * ps / cps)), crs)
    ll = lonlat_box(frame, 0.3)
    isos = land_isos(ll)
    tolc = tol_bucket(cps / 2)
    land_c = cov(land_geoms(isos, ll, crs, tolc), cg, 2)
    sel_c = selection_cov(parts, crs, cg, tolc, land_c, clip, 2)
    island_c = islands(parts, crs, cg, tolc, land_c, sel_c, clip, float(s["island_km"]) * 1000)
    if island_c is not None:
        sel_c = np.maximum(sel_c, island_c * land_c)
    if s["sea"] == "band":
        sea_c = sea_band(sel_c, land_c, cps, band)
    else:
        sea_c = np.full(sel_c.shape, 1.0 if s["sea"] == "frame" else 0.0, np.float32)
    shadow_c = ndimage.gaussian_filter(sel_c, 0.006 * W * ps / cps)
    log("elevation overview")
    # statistics and masks only: always the surface model, so they don't depend on the elevation-data setting
    dem_c, level = _demc.get(gkey(cg), lambda: dem.read_grid(cg, log, "copernicus"))

    if stats_from is not None:
        stats = dict(stats_from.stats)
    else:
        v = dem_c[sel_c > 0.5]
        if v.size < 16:
            v = dem_c.ravel()
        lo, hi = np.percentile(v, [0.5, 99.5])
        relief = max(float(hi - lo), 20.0)
        stats = dict(hmax=float(v.max()), hmin=float(v.min()), relief=relief,
                     quantiles=[float(x) for x in np.percentile(v, np.arange(101))],
                     boost=float(np.clip((2500 / relief) ** 0.9, 1, 12)),
                     ps_ref=ps / float(s["supersample"]))
    stats["hmax_frame"] = float(dem_c.max())
    log(f"context ready in {time.time() - t0:.1f}s")
    return Ctx(key=key, sel_key=sk, W=W, H=H, crs=crs, frame=frame, fx=int(round(margin)), fy=int(round(map_top)),
               ss=float(s["supersample"]), parts=parts, tops=tops, isos=isos, lonlat=ll, coarse=cg, dem_c=dem_c,
               sel_c=sel_c, land_c=land_c, sea_c=sea_c, island_c=island_c, shadow_c=shadow_c, dem_level=level, stats=stats, title=title,
               sub_lines=sub_lines, y_title=y_title, y_sub=y_sub, ts=ts, sbs=sbs, yb=H - foot_pad, footer=footer,
               used=used)


# ----------------------------------------------------------------------------- per-frame vector data

def _tol(ctx):
    return tol_bucket(ctx.frame.ps / 3)


def chaikin(xy, n):
    for _ in range(n):
        if len(xy) < 3:
            break
        a = 0.75 * xy[:-1] + 0.25 * xy[1:]
        b = 0.25 * xy[:-1] + 0.75 * xy[1:]
        mid = np.empty((2 * len(a), 2))
        mid[0::2], mid[1::2] = a, b
        xy = np.vstack([xy[:1], mid[1:-1], xy[-1:]])
    return xy


def edge_distance(ctx):
    """Distance (m) from each coarse pixel to the selection's outline."""
    def mk():
        inside = ctx.sel_c > 0.5
        return np.where(inside, ndimage.distance_transform_edt(inside),
                        ndimage.distance_transform_edt(~inside)) * ctx.coarse.ps
    return _data.get(("edge", ctx.key), mk)


def rivers_data(ctx, min_flow, smooth, edge):
    def load():
        df = pyogrio.read_dataframe(C.HYDRO_DIR / "rivers.gpkg", bbox=ctx.lonlat, columns=["DIS_AV_CMS"],
                                    where=f"DIS_AV_CMS >= {float(min_flow)}")
        if not len(df):
            return None
        geoms = np.asarray(df.geometry.values)
        if smooth > 0:      # HydroRIVERS follows a 15" grid: take the stair steps out before rounding the curves
            geoms = shapely.simplify(geoms, 0.0007 * smooth)
        geoms = project(geoms, ctx.crs)
        coords, idx = shapely.get_coordinates(geoms, return_index=True)
        cuts = np.flatnonzero(np.diff(idx)) + 1
        lines = [chaikin(c, min(int(smooth), 4)) for c in np.split(coords, cuts)]
        q = df["DIS_AV_CMS"].to_numpy(np.float64)[np.unique(idx)]
        if edge:            # drop rivers that mostly follow the outline (border rivers such as the Danube)
            de = edge_distance(ctx)
            lim = 2.5 * ctx.coarse.ps + 600
            keep = []
            for ln in lines:
                cx = np.clip(((ln[:, 0] - ctx.coarse.x0) / ctx.coarse.ps).astype(int), 0, ctx.coarse.w - 1)
                cy = np.clip(((ctx.coarse.y1 - ln[:, 1]) / ctx.coarse.ps).astype(int), 0, ctx.coarse.h - 1)
                keep.append(np.median(de[cy, cx]) > lim)
            keep = np.array(keep)
            lines = [ln for ln, k in zip(lines, keep) if k]
            q = q[keep]
            if not lines:
                return None
        lens = np.array([len(x) for x in lines])
        arr = shapely.linestrings(np.vstack(lines), indices=np.repeat(np.arange(len(lines)), lens))
        bounds = shapely.bounds(arr)
        # biggest river inside the selection sets the widest line
        mids = np.array([ln[len(ln) // 2] for ln in lines])
        cx = ((mids[:, 0] - ctx.coarse.x0) / ctx.coarse.ps).astype(int)
        cy = ((ctx.coarse.y1 - mids[:, 1]) / ctx.coarse.ps).astype(int)
        ok = (cx >= 0) & (cy >= 0) & (cx < ctx.coarse.w) & (cy < ctx.coarse.h)
        inside = np.zeros(len(q), bool)
        inside[ok] = ctx.sel_c[cy[ok], cx[ok]] > 0.3
        qmax = float(q[inside].max()) if inside.any() else float(q.max())
        order = np.argsort(q)
        return arr[order], bounds[order], q[order], qmax
    return _data.get(("rivers", ctx.key, float(min_flow), int(smooth), bool(edge)), load)


def lakes_data(ctx, min_km2):
    def load():
        df = pyogrio.read_dataframe(C.HYDRO_DIR / "lakes.gpkg", bbox=ctx.lonlat, columns=["Lake_area"],
                                    where=f"Lake_area >= {float(min_km2)}")
        if not len(df):
            return []
        return list(project(np.asarray(df.geometry.values), ctx.crs, _tol(ctx)))
    return _data.get(("lakes", ctx.key, float(min_km2)), load)


def border_mode(ctx, mode):
    if mode != "auto":
        return mode
    adds = [p for p in ctx.parts if p.op == "add"]
    if len(adds) >= 2:
        return "items"
    k = str(adds[0].key[1]) if adds else ""
    if k.startswith("gadm:"):
        lvl = k.count(".")
        return {0: "admin1", 1: "admin2"}.get(lvl, "none")
    return "none"


def borders_data(ctx, mode, clip):
    mode = border_mode(ctx, mode)
    if mode == "none":
        return boundary_lines([])

    def load():
        tol = _tol(ctx)
        if mode == "items":
            adds = [p for p in ctx.parts if p.op == "add"]
            if len(adds) < 2:
                return boundary_lines([])
            return boundary_lines([_geo.get((p.key, ctx.crs, tol), lambda p=p: project(p.fn(), ctx.crs, tol))
                                   for p in adds])
        if mode == "countries":
            return boundary_lines(land_geoms(ctx.isos, ctx.lonlat, ctx.crs, tol))
        lvl = {"admin1": 1, "admin2": 2}[mode]
        geoms = []
        keys = [str(p.key[1]) for p in ctx.parts if p.op == "add"]
        isos = ctx.isos
        if keys and all(k.startswith("gadm:") for k in keys):
            isos = sorted({k[5:8] for k in keys})
        for iso in isos:
            v = land_index()[iso]
            if not v["europe"]:
                continue
            layers = [x[0] for x in pyogrio.list_layers(v["path"])]
            use = f"ADM_ADM_{lvl}" if f"ADM_ADM_{lvl}" in layers else "ADM_ADM_0"
            col = f"ENGTYPE_{use[-1]}"
            df = pyogrio.read_dataframe(v["path"], layer=use, bbox=ctx.lonlat, columns=[col] if use[-1] != "0" else [])
            if col in df:      # lakes and lagoons stored as units (Peipus, IJsselmeer…) would outline their shores
                df = df[~df[col].fillna("").str.lower().eq("water body")]
            gs = shapely.clip_by_rect(np.asarray(df.geometry.values), *ctx.lonlat)
            geoms += list(project(gs, ctx.crs, tol))
        return boundary_lines(geoms)
    return _data.get(("borders", ctx.key, mode), load)


@lru_cache(1)
def cities_table():
    import pandas as pd
    df = pd.read_csv(C.DATA / "cities1000.txt", sep="\t", header=None, usecols=[1, 4, 5, 7, 14], quoting=3,
                     names=["name", "lat", "lon", "code", "pop"], keep_default_na=False,
                     dtype={"name": str, "lat": float, "lon": float, "code": str, "pop": np.int64})
    b = C.EUROPE_BOX
    df = df[~df.code.isin(["PPLX", "PPLH", "PPLQ", "PPLW", "PPLCH"])]     # city districts, historical, abandoned
    df = df[(df.lon >= b[0]) & (df.lon <= b[2]) & (df.lat >= b[1]) & (df.lat <= b[3])]
    return df.sort_values("pop", ascending=False).reset_index(drop=True)


def city_layout(ctx, s):
    keys = ["cities", "city_min_pop", "city_max", "city_dot", "city_label", "capitals"]

    def build():
        df = cities_table()
        lb = ctx.lonlat
        df = df[(df["pop"] >= float(s["city_min_pop"])) & (df.lon >= lb[0]) & (df.lon <= lb[2]) &
                (df.lat >= lb[1]) & (df.lat <= lb[3])]
        if not len(df):
            return []
        px, py = ctx.to_page(df.lon.to_numpy(), df.lat.to_numpy())
        cx = ((px - ctx.fx) * ctx.frame.ps / ctx.coarse.ps).astype(int)
        cy = ((py - ctx.fy) * ctx.frame.ps / ctx.coarse.ps).astype(int)
        ok = (cx >= 0) & (cy >= 0) & (cx < ctx.coarse.w) & (cy < ctx.coarse.h)
        ok[ok] = ctx.sel_c[cy[ok], cx[ok]] > 0.5
        df, px, py = df[ok], px[ok], py[ok]
        W = ctx.W
        r = float(s["city_dot"]) / 1000 * W / 2
        size = float(s["city_label"]) / 1000 * W
        placed, boxes = [], []
        fx0, fy0, fx1, fy1 = ctx.fx, ctx.fy, ctx.fx + ctx.frame.w, ctx.fy + ctx.frame.h

        def hit(b):
            return any(b[0] < o[2] and b[2] > o[0] and b[1] < o[3] and b[3] > o[1] for o in boxes)

        for (name, code, pop), x, y in zip(df[["name", "code", "pop"]].itertuples(index=False), px, py):
            if len(placed) >= int(s["city_max"]):
                break
            cap = code == "PPLC" and bool(s["capitals"])
            rr = r * (1.35 if cap else 1.0)
            dot = (x - rr - 1, y - rr - 1, x + rr + 1, y + rr + 1)
            if rr > 0 and hit(dot):
                continue
            label = None
            if size >= 4:
                fnt = R.font(size * (1.12 if cap else 1.0), 600 if cap else 500)
                gap = rr + 0.35 * size
                for ax, ay, anchor in ((x + gap, y, "lm"), (x - gap, y, "rm"), (x, y - gap, "md"), (x, y + gap, "ma")):
                    b = fnt.getbbox(name, anchor=anchor)
                    bb = (ax + b[0] - 2, ay + b[1] - 2, ax + b[2] + 2, ay + b[3] + 2)
                    if bb[0] >= fx0 and bb[2] <= fx1 and bb[1] >= fy0 and bb[3] <= fy1 and not hit(bb):
                        label = (ax, ay, anchor, fnt.size, 600 if cap else 500, bb)
                        break
                if label is None:
                    continue
                boxes.append(label[5])
            if rr > 0:
                boxes.append(dot)
            placed.append(dict(name=name, x=float(x), y=float(y), r=rr, cap=cap, label=label))
        return placed
    if not s["cities"]:
        return []
    return _cities.get((ctx.key, tuple(str(s[k]) for k in keys)), build)


# ----------------------------------------------------------------------------- terrain

def light(h, ps, s, ex):
    hz = (h * ex).astype(np.float32)
    gy, gx = np.gradient(hz, ps)
    inv = (1.0 / np.sqrt(gx * gx + gy * gy + 1.0)).astype(np.float32)
    az, alt = math.radians(float(s["sun_az"])), math.radians(float(s["sun_alt"]))
    lx, ly, lz = math.sin(az) * math.cos(alt), math.cos(az) * math.cos(alt), math.sin(alt)
    lam = np.clip((-gx * lx + gy * ly + lz) * inv, 0, None)
    del gx, gy
    hmax = float(hz.max())
    with _numba:
        vis = (R.sun_visibility(hz, ps, az, alt, math.radians(float(s["sun_soft"])), hmax) if s["shadows"]
               else np.ones_like(hz))
        sky = R.sky_view(hz, ps, 16, float(s["sky_radius_km"]) * 1000 / ps, hmax)
    sun_k, sky_k = float(s["sun"]), float(s["sky"])
    flat = max(sun_k * math.sin(alt) + sky_k, 1e-3)
    direct = (sun_k / flat) * lam * vis
    ambient = (sky_k / flat) * sky * (0.5 + 0.5 * inv)
    return direct.astype(np.float32), ambient.astype(np.float32)


def colour(h, direct, ambient, stops, s):
    albedo = R.ramp(h, stops)
    sat = float(s["saturation"])
    if sat != 1.0:
        lum = albedo @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        albedo = np.clip(lum[..., None] + (albedo - lum[..., None]) * sat, 0, None)
    lt = direct[..., None] * lin(s["sun_tint"]) + ambient[..., None] * lin(s["sky_tint"])
    if float(s["gamma"]) != 1.0:
        lt = np.power(lt, float(s["gamma"]))
    rgb = albedo * lt * float(s["brightness"])
    k = 0.8
    hi = rgb > k
    rgb[hi] = k + (1 - k) * np.tanh((rgb[hi] - k) / (1 - k))
    return rgb


def _resize(a, w, h):
    if a.shape[1] == w and a.shape[0] == h:
        return a
    return np.asarray(Image.fromarray(a).resize((w, h), Image.Resampling.LANCZOS))


LIGHT_KEYS = ["exaggeration", "auto_exaggeration", "smooth", "sun_az", "sun_alt", "shadows", "sun_soft", "sun", "sky",
              "sky_radius_km"]
COLOR_KEYS = ["palette", "palette_mode", "palette_top_m", "saturation", "brightness", "sun_tint", "sky_tint", "gamma",
              "palette_stops"]


# elevation is read with its padding rounded up to one of these (the GPU preview uses the same, see GPU_PAD): the
# reader's results depend a little on the area read, so equal reads keep the browser's preview equal to the server's
PAD_BUCKETS = (256, 512, 1024)


def pad_grid(gw, p):
    return R.Grid(gw.x0 - p * gw.ps, gw.y1 + p * gw.ps, gw.ps, gw.w + 2 * p, gw.h + 2 * p, gw.crs)


def terrain_grids(ctx, s, g):
    """The grids terrain() works on. gw: g at the supersampled resolution; pw: the padding around it that the
    shadow rays and the valley darkening reach into; ex: the effective vertical exaggeration."""
    gw = g.scaled(ctx.ss)
    ps_w = gw.ps
    ex = ctx.ex(s, ps_w)
    alt = math.radians(max(float(s["sun_alt"]) - float(s["sun_soft"]), 2.0))
    ray = ctx.stats["hmax_frame"] * 1.1 * ex / math.tan(alt) / ps_w if s["shadows"] else 0
    pw = int(min(1500, max(ray, float(s["sky_radius_km"]) * 1000 / ps_w))) + 4
    return gw, ps_w, ex, pw


def dem_padded(gw, pb, src, use=True, progress=None):
    """Elevation on gw plus pb pixels on every side. Reads are cached by padding bucket, so a new sun height or
    mountain height (which change the padding needed) reuses the cached read instead of reading the tiles again."""
    gb = pad_grid(gw, pb)
    return _demw.get((gkey(gb), src), lambda: dem.read_grid(gb, progress, src)[0], use)


def terrain(ctx, s, g, use=True, progress=None):
    """Lit, coloured terrain (linear RGB) on page-resolution grid g."""
    gw, ps_w, ex, pw = terrain_grids(ctx, s, g)
    gp = pad_grid(gw, pw)
    src = s.get("dem_source", "fabdem")
    dk = (gkey(gp), src)
    lk = (dk, tuple(str(s[k]) for k in LIGHT_KEYS), ctx.stats["ps_ref"], ctx.stats["boost"])
    pb = next((b for b in PAD_BUCKETS if b >= pw), pw)
    o = pb - pw

    def mk_light():
        raw = dem_padded(gw, pb, src, use, progress)[o:o + gp.h, o:o + gp.w]
        sigma = float(s["smooth"]) * ctx.stats["ps_ref"] / ps_w
        h = ndimage.gaussian_filter(raw, sigma) if sigma > 0.05 else raw
        d, a = light(h, ps_w, s, ex)
        c = (slice(pw, pw + gw.h), slice(pw, pw + gw.w))
        return h[c].copy(), d[c].copy(), a[c].copy()

    stops = ctx.stops(s)
    ck = (lk, tuple(str(s.get(k)) for k in COLOR_KEYS), str(stops))

    def mk_rgb():
        h, d, a = _light.get(lk, mk_light, use)
        rgb = colour(h, d, a, stops, s)
        return np.stack([_resize(rgb[..., k], g.w, g.h) for k in range(3)], -1)

    return _rgb.get(ck, mk_rgb, use)


# ----------------------------------------------------------------------------- one window of the map

def pad_px(ctx, s):
    W = ctx.W
    return int(max(float(s["slab"]) / 1000 * W, 3 * 0.0012 * W, float(s["border_width"]) / 1000 * W,
                   float(s["outline_width"]) / 1000 * W, 4)) + 4


def river_cov(ctx, s, g):
    """Rivers on g: width and opacity grow with the logarithm of mean flow; biggest in the selection = widest."""
    rd = rivers_data(ctx, s["river_min_flow"], s["river_smooth"], s["river_edge"])
    if rd is None:
        return None
    lines, bounds, q, qmax = rd
    W = ctx.W
    qmin = float(s["river_min_flow"])
    span = math.log(max(qmax / qmin, 1.0001))
    wmin, wmax = float(s["river_width_min"]) / 1000 * W, float(s["river_width_max"]) / 1000 * W
    curve, fade = float(s["river_width_curve"]), float(s["river_fade"])
    pad = wmax * g.ps
    rect = grect(g)
    items = []
    for c, i in lines_in(lines, bounds, (rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad)):
        t = min(1.0, max(0.0, math.log(max(q[i], qmin) / qmin) / span))
        items.append((c, wmin + (wmax - wmin) * t ** curve, 1 - fade * (1 - t)))
    return draw_lines(items, g) if items else None


LAYERS = ["sel", "neigh", "sea", "rim", "shadow", "slab_t", "slab_s", "rivers", "lakes", "border", "outline"]


def window_layers(ctx, s, wx, wy, ww, wh, use=True):
    """Everything render_window draws around and over the terrain, as coverage masks (0..1) on g, the window
    [wx, wx+ww) x [wy, wy+wh) of the frame plus P pixels on each side. Missing layers are None. The masks depend
    only on shapes and widths; compose() (and the browser's GPU style preview) apply the colours and strengths."""
    W = ctx.W
    P = pad_px(ctx, s)
    g = subgrid(ctx.frame, wx - P, wy - P, ww + 2 * P, wh + 2 * P)
    tol = tol_bucket(g.ps / 3)
    vk = (gkey(g), tol)
    clip = bool(s["clip_to_land"])
    land = _vec.get(("land", vk, ctx.key), lambda: cov(land_geoms(ctx.isos, ctx.lonlat, ctx.crs, tol), g), use)

    def mk_sel():
        a = selection_cov(ctx.parts, ctx.crs, g, tol, land, clip)
        if ctx.island_c is not None:
            a = np.maximum(a, (sample(ctx.island_c, ctx.coarse, g) > 0.5) * land)
        return a
    sel = _vec.get(("sel", vk, ctx.key), mk_sel, use)
    L = dict.fromkeys(LAYERS)
    L["sel"], L["neigh"] = sel, land * (1 - sel)

    if s["sea"] == "band":
        k = 2.5 * ctx.coarse.ps / g.ps
        sea = np.clip((sample(ctx.sea_c, ctx.coarse, g) - 0.5) * k + 0.5, 0, 1) * (1 - land)
    elif s["sea"] == "frame":
        sea = 1 - land
    else:
        sea = np.zeros_like(land)
    L["sea"] = sea
    if sea.any():
        L["rim"] = ndimage.gaussian_filter(land, 0.0012 * W) * sea
    off = 0.004 * W * g.ps
    L["shadow"] = sample(ctx.shadow_c, ctx.coarse, g, dx=off / 2, dy=off)
    if float(s["slab"]) > 0:
        # the extruded edge: n copies of the selection shifted down, each a shade lighter. Laid over an image one by
        # one they give img * slab_t + slab colour * slab_s, so the colour can change without redrawing them.
        n = max(1, int(float(s["slab"]) / 1000 * W))
        t, u = np.ones_like(sel), np.zeros_like(sel)
        for k in np.unique(np.linspace(n, 1, min(n, 40)).astype(int))[::-1]:
            a = np.roll(sel, k, 0)
            a[:k] = 0
            a = a * (1 - sea)
            t, u = t * (1 - a), u * (1 - a) + (0.9 + 0.25 * (n - k) / n) * a
        L["slab_t"], L["slab_s"] = t, u

    if s["lakes"]:
        L["lakes"] = _vec.get(("lakes", vk, ctx.key, s["lake_min_km2"]), lambda: cov(lakes_data(ctx, s["lake_min_km2"]), g),
                              use)
    if s["rivers"]:
        rk = ("rivers", vk, ctx.key) + tuple(str(s[k]) for k in ("river_min_flow", "river_smooth", "river_edge",
                                                                    "river_width_min", "river_width_max",
                                                                    "river_width_curve", "river_fade"))
        L["rivers"] = _vec.get(rk, lambda: river_cov(ctx, s, g), use)

    need_b = s["borders"] != "none" and float(s["border_width"]) > 0
    if need_b or s["outline"]:
        inside = sel > 0.5
        d_in = ndimage.distance_transform_edt(inside)
        d_out = ndimage.distance_transform_edt(~inside)
        sd = np.where(inside, d_in + sel - 1.5, -(d_out - sel - 0.5)).astype(np.float32)
        if need_b:
            bw = float(s["border_width"]) / 1000 * W
            lines, bounds = borders_data(ctx, s["borders"], clip)
            rect = grect(g)
            pad = bw * g.ps
            items = [(c, bw, 1.0) for c, _ in lines_in(lines, bounds, (rect[0] - pad, rect[1] - pad,
                                                                         rect[2] + pad, rect[3] + pad))]
            if items:
                b = draw_lines(items, g) * np.clip(sd - bw / 2, 0, 1)
                if L["lakes"] is not None:        # also hide unit edges that run along a lake shore
                    r = max(1, int(round(bw * 0.75)))
                    b *= 1 - ndimage.maximum_filter(L["lakes"], size=2 * r + 1)
                L["border"] = b
        if s["outline"]:
            ow = float(s["outline_width"]) / 1000 * W
            L["outline"] = np.clip(ow / 2 + 0.5 - np.abs(sd), 0, 1)
    return g, P, L


def compose(rgb, L, s):
    """The map in linear RGB: background, sea, extruded edge, the terrain inside the selection (with rivers and
    lakes), faded neighbours, borders and outline. The GPU style preview (app/static/gpu.js) mirrors this step."""
    bg = lin(s["background"])
    img = np.empty(rgb.shape, np.float32)
    img[:] = bg
    if float(s["drop_shadow"]) > 0:
        img *= (1 - float(s["drop_shadow"]) * L["shadow"])[..., None]
    sea_col = lin(s["sea_color"])
    img = over(img, sea_col, L["sea"])
    if float(s["coast_rim"]) > 0 and L["rim"] is not None:
        img = over(img, sea_col ** 3, float(s["coast_rim"]) * 0.5 * L["rim"])
    if L["slab_t"] is not None:
        img = img * L["slab_t"][..., None] + lin(s["slab_color"]) * L["slab_s"][..., None]
    land_img, n_img = rgb, rgb
    if L["rivers"] is not None:
        land_img = over(land_img, lin(s["river_color"]), L["rivers"])
        n_img = over(n_img, lin(s["river_color"]), L["rivers"] * 0.45)
    if L["lakes"] is not None:
        land_img = over(land_img, lin(s["lake_color"]), L["lakes"])
        n_img = over(n_img, lin(s["lake_color"]), L["lakes"])
    sel = L["sel"]
    if s["neighbours"]:
        neigh = L["neigh"]
        o, sat = float(s["neighbours_opacity"]), float(s["neighbours_saturation"])
        lum = n_img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        nimg = lum[..., None] + (n_img - lum[..., None]) * sat
        nimg = bg * (1 - o) + nimg * o
        img = img * (1 - sel - neigh)[..., None] + land_img * sel[..., None] + nimg * neigh[..., None]
    else:
        img = img * (1 - sel)[..., None] + land_img * sel[..., None]
    if L["border"] is not None:
        img = over(img, lin(s["border_color"]), L["border"] * float(s["border_opacity"]))
    if L["outline"] is not None:
        img = over(img, lin(s["outline_color"]), L["outline"])
    return img


def render_window(ctx, s, wx, wy, ww, wh, use=True, progress=None):
    """Frame pixels [wx, wx+ww) x [wy, wy+wh) as sRGB uint8."""
    g, P, L = window_layers(ctx, s, wx, wy, ww, wh, use)
    img = compose(terrain(ctx, s, g, use, progress), L, s)
    img = img[P:P + wh, P:P + ww]
    return (R.to_srgb(img) * 255 + 0.5).astype(np.uint8)


# ----------------------------------------------------------------------------- page text

def credits_lines(ctx, s):
    cop = "Copernicus DEM GLO-30 (© DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018, " \
          "provided under COPERNICUS by the European Union and ESA)"
    if dem.source_for(ctx.frame.ps / ctx.ss, s.get("dem_source", "fabdem")) == "FABDEM":
        a = "Elevation: FABDEM V1-2 (Hawker et al. 2022, University of Bristol, CC BY-NC-SA 4.0), derived from " + cop
    else:
        a = "Elevation: " + cop
    b = ["Borders: GADM 4.1"]
    if "cshapes" in ctx.used:
        b.append("CShapes 2.0")
    if "historical" in ctx.used:
        b.append("historical-basemaps")
    if "ne" in ctx.used:
        b.append("Natural Earth")
    line2 = ", ".join(b)
    if s["rivers"] or s["lakes"]:
        line2 += " · Rivers and lakes: HydroSHEDS"
    if s["cities"]:
        line2 += " · Places: GeoNames"
    return [a, line2]


def _mix(a, b, t):
    ca, cb = R.hex2rgb(a), R.hex2rgb(b)
    c = (ca * (1 - t) + cb * t) * 255
    return "#%02x%02x%02x" % tuple(int(round(v)) for v in c)


def draw_overlays(im, ctx, s, ox=0, oy=0):
    """Cities, title, subtitle, legend, scale bar and credits, drawn on a PIL image whose origin is page (ox, oy)."""
    dr = ImageDraw.Draw(im)
    W = ctx.W
    for c in city_layout(ctx, s):
        x, y, r = c["x"] - ox, c["y"] - oy, c["r"]
        col, halo = s["city_color"], s["city_halo_color"]
        if r > 0:
            if c["cap"]:
                dr.ellipse((x - r, y - r, x + r, y + r), outline=col, width=max(1, int(r * 0.45)))
                dr.ellipse((x - r * 0.45, y - r * 0.45, x + r * 0.45, y + r * 0.45), fill=col)
            else:
                dr.ellipse((x - r, y - r, x + r, y + r), fill=col,
                           outline=halo if s["city_halo"] else None, width=max(1, int(r * 0.3)))
        if c["label"]:
            ax, ay, anchor, size, weight, _ = c["label"]
            fnt = R.font(size, weight)
            kw = dict(stroke_width=max(1, int(size * 0.12)), stroke_fill=halo) if s["city_halo"] else {}
            dr.text((ax - ox, ay - oy), c["name"], font=fnt, fill=col, anchor=anchor, **kw)

    cx = W / 2 - ox
    if ctx.y_title:
        dr.text((cx, ctx.y_title - oy), ctx.title, font=R.font(ctx.ts, 700), fill=s["text"], anchor="ms")
    for y, ln in zip(ctx.y_sub, ctx.sub_lines):
        dr.text((cx, y - oy), ln, font=R.font(ctx.sbs, 300), fill=s["subtext"], anchor="ms")
    if not ctx.footer:
        return
    fine = s["finetext"]
    yb = ctx.yb - oy
    x0 = ctx.fx - ox
    fs = R.font(0.0062 * W, 400)
    by = yb - 0.052 * W
    bar_w, bar_h = 0.16 * W, 0.0045 * W
    thin = max(1, W // 2400)
    sx = x0
    if s["legend"]:
        stops = ctx.stops(s)
        v0, v1 = stops[0][0], stops[-1][0]
        vals = np.linspace(v0, v1, max(2, int(bar_w)))
        bar = (R.to_srgb(R.ramp(vals, stops)) * 255).astype(np.uint8)
        im.paste(Image.fromarray(np.repeat(bar[None], max(1, int(bar_h)), 0)), (int(x0), int(by)))
        span = max(v1 - v0, 1e-6)
        step = next(m * 10 ** e for e in range(-1, 6) for m in (1, 2, 2.5, 5) if span / (m * 10 ** e) <= 3.5)
        t = math.ceil(v0 / step) * step
        while t < v0 + span * 0.78:
            px = x0 + bar_w * (t - v0) / span
            dr.line([(px, by + bar_h), (px, by + bar_h + 0.003 * W)], fill=fine, width=thin)
            dr.text((px, by + bar_h + 0.0105 * W), f"{t:g}", font=fs, fill=fine, anchor="ms")
            t += step
        dr.text((x0 + bar_w, by + bar_h + 0.0105 * W), f"{int(round(v1))} m", font=fs, fill=fine, anchor="rs")
        dr.text((x0, by - 0.006 * W), "Elevation", font=fs, fill=fine, anchor="ls")
        sx = x0 + bar_w + 0.04 * W
    if s["scalebar"]:
        want = 0.11 * ctx.frame.w * ctx.frame.ps / 1000
        km = max([k for k in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000) if k <= max(1, want)])
        L = km * 1000 / ctx.frame.ps
        dr.line([(sx, by + bar_h / 2), (sx + L, by + bar_h / 2)], fill=fine, width=max(1, W // 1600))
        for t in (0, 0.5, 1):
            dr.line([(sx + L * t, by - 0.002 * W), (sx + L * t, by + bar_h + 0.002 * W)], fill=fine, width=thin)
            dr.text((sx + L * t, by + bar_h + 0.0105 * W), f"{km * t:g}", font=fs, fill=fine, anchor="ms")
        dr.text((sx + L + fs.getlength(f"{km:g}") / 2 + 0.004 * W, by + bar_h + 0.0105 * W), "km", font=fs, fill=fine,
                anchor="ls")
    if s["credits"]:
        rule = _mix(s["background"], fine, 0.35)
        dr.line([(x0, yb - 0.012 * W), (x0 + 0.16 * W, yb - 0.012 * W)], fill=rule, width=thin)
        f2 = R.font(0.0048 * W, 400)
        y = yb - 0.004 * W
        for ln in credits_lines(ctx, s):
            dr.text((x0, y), ln, font=f2, fill=fine, anchor="ls")
            y += 0.0068 * W


# ----------------------------------------------------------------------------- public entry points

def info(ctx, s):
    return dict(W=ctx.W, H=ctx.H, frame=[ctx.fx, ctx.fy, ctx.frame.w, ctx.frame.h], title=ctx.title,
                subtitle=ctx.sub_lines, ps=ctx.frame.ps, crs=ctx.crs, dem_level=ctx.dem_level,
                hmax=round(ctx.stats["hmax"]), relief=round(ctx.stats["relief"]),
                exaggeration=round(ctx.ex(s), 2), boost=round(ctx.stats["boost"], 2),
                work_ps=round(ctx.frame.ps / ctx.ss, 1), dem_full=dem.level_for(ctx.frame.ps / ctx.ss)[2],
                dem_source=dem.source_for(ctx.frame.ps / ctx.ss, s.get("dem_source", "fabdem")))


def overview(sel, user, progress=None):
    """Whole poster at OVERVIEW_W px wide. Returns (PIL image, info of the full-size poster)."""
    s = merged(user)
    main = get_ctx(sel, s, progress)
    small = dict(s, page_width=min(OVERVIEW_W, int(s["page_width"])))
    ctx = get_ctx(sel, small, progress, stats_from=main)
    im = Image.new("RGB", (ctx.W, ctx.H), s["background"])
    im.paste(Image.fromarray(render_window(ctx, small, 0, 0, ctx.frame.w, ctx.frame.h, progress=progress)),
             (ctx.fx, ctx.fy))
    draw_overlays(im, ctx, small)
    return im, info(main, s)


def preview(sel, user, cx, cy, w, h, progress=None):
    """A w x h crop of the full-size page centred at page fraction (cx, cy), at 1:1."""
    s = merged(user)
    ctx = get_ctx(sel, s, progress)
    w, h = min(int(w), ctx.W), min(int(h), ctx.H)
    x0 = int(min(max(cx * ctx.W - w / 2, 0), ctx.W - w))
    y0 = int(min(max(cy * ctx.H - h / 2, 0), ctx.H - h))
    im = Image.new("RGB", (w, h), s["background"])
    # part of the map frame inside the crop
    mx0, my0 = max(x0, ctx.fx), max(y0, ctx.fy)
    mx1, my1 = min(x0 + w, ctx.fx + ctx.frame.w), min(y0 + h, ctx.fy + ctx.frame.h)
    if mx1 > mx0 and my1 > my0:
        arr = render_window(ctx, s, mx0 - ctx.fx, my0 - ctx.fy, mx1 - mx0, my1 - my0, progress=progress)
        im.paste(Image.fromarray(arr), (mx0 - x0, my0 - y0))
    draw_overlays(im, ctx, s, x0, y0)
    corners = [ctx.to_lonlat(px, py) for px, py in ((x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h))]
    return im, dict(info(ctx, s), crop=[x0, y0, w, h], crop_lonlat=[[float(a), float(b)] for a, b in corners])


def render_full(sel, user, out_path, progress=None):
    s = merged(user)
    log = progress or (lambda *a, **k: None)
    ctx = get_ctx(sel, s, log)
    page = Image.new("RGB", (ctx.W, ctx.H), s["background"])
    tiles = [(x, y) for y in range(0, ctx.frame.h, TILE) for x in range(0, ctx.frame.w, TILE)]
    t0 = time.time()
    for i, (x, y) in enumerate(tiles):
        eta = "" if i == 0 else f", about {(time.time() - t0) / i * (len(tiles) - i):.0f} s left"
        log(f"tile {i + 1}/{len(tiles)}{eta}", i / len(tiles))
        arr = render_window(ctx, s, x, y, min(TILE, ctx.frame.w - x), min(TILE, ctx.frame.h - y), use=False,
                            progress=lambda m: log(f"tile {i + 1}/{len(tiles)}: {m}", i / len(tiles)))
        page.paste(Image.fromarray(arr), (ctx.fx + x, ctx.fy + y))
    log("text and saving", 0.99)
    draw_overlays(page, ctx, s)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    page.save(out_path, compress_level=4)
    out_path.with_suffix(".json").write_text(json.dumps({"selection": sel, "settings": user}, indent=1,
                                                        ensure_ascii=False), "utf-8")
    return out_path, info(ctx, s)


# ----------------------------------------------------------------------------- style sample

# Fixed sample areas for the style preview: a selection, and the spot (lon, lat) the preview is centred on.
SAMPLES = {
    "coast": dict(name="Coast and mountains: Rijeka and Kvarner, Croatia",
                  sel={"items": [{"id": "gadm:HRV", "op": "add"}, {"id": "gadm:SVN", "op": "add"}]}, lon=14.42, lat=45.33),
    "alps": dict(name="High Alps: Jungfrau and Lake Thun, Switzerland",
                 sel={"items": [{"id": "gadm:CHE", "op": "add"}]}, lon=7.85, lat=46.62),
    "flat": dict(name="Flat land and lakes: Tartu and Lake Peipus, Estonia",
                 sel={"items": [{"id": "gadm:EST", "op": "add"}]}, lon=27.0, lat=58.32),
}
# page-layout settings the sample ignores, so the sample spot and its scale stay put
SAMPLE_FIXED = ["page_aspect", "margin", "title", "subtitle", "subtitle_auto", "title_size", "subtitle_size", "legend",
                "scalebar", "credits"]


def style_sample(key, user, w, h, progress=None):
    """The style preview: a w x h piece, at full size, of a poster of a fixed sample area, drawn with `user` settings."""
    sm = SAMPLES.get(key) or SAMPLES["coast"]
    u = {k: v for k, v in user.items() if k not in SAMPLE_FIXED}
    ctx = get_ctx(sm["sel"], merged(u), progress)
    px, py = ctx.to_page(sm["lon"], sm["lat"])
    im, inf = preview(sm["sel"], u, float(px) / ctx.W, float(py) / ctx.H, w, h, progress)
    inf["sample"] = sm["name"]
    return im, inf


GPU_PAD = PAD_BUCKETS          # padding of the elevation sent to the browser (texture size limits the top)


def _matte(ctx, s, x0, y0, w, h):
    """Cities and page text over the crop as straight-alpha RGBA: drawn once on black and once on white, alpha and
    colour come from the difference, so the browser can lay them over any map exactly as PIL would."""
    blk, wht = Image.new("RGB", (w, h), (0, 0, 0)), Image.new("RGB", (w, h), (255, 255, 255))
    draw_overlays(blk, ctx, s, x0, y0)
    draw_overlays(wht, ctx, s, x0, y0)
    b, wt = np.asarray(blk, np.float32), np.asarray(wht, np.float32)
    a = np.clip(1 - (wt - b).mean(-1) / 255, 0, 1)
    col = np.clip(b / np.maximum(a, 1e-6)[..., None], 0, 255)
    return np.dstack([np.round(col), np.round(a * 255)]).astype(np.uint8)


def gpu_sample(key, user, w, h, have_dem=None, min_pad=0, progress=None):
    """What the browser needs to draw the style preview itself: shape layers and overlay for the crop that
    style_sample() shows, and (unless the browser already has it) the padded elevation the terrain is lit from.
    Returns (header, [(name, array)])."""
    sm = SAMPLES.get(key) or SAMPLES["coast"]
    u = {k: v for k, v in user.items() if k not in SAMPLE_FIXED}
    s = merged(u)
    ctx = get_ctx(sm["sel"], s, progress)
    px, py = ctx.to_page(sm["lon"], sm["lat"])
    w, h = min(int(w), ctx.W), min(int(h), ctx.H)
    x0 = int(min(max(float(px) - w / 2, 0), ctx.W - w))
    y0 = int(min(max(float(py) - h / 2, 0), ctx.H - h))
    mx0, my0 = max(x0, ctx.fx), max(y0, ctx.fy)
    mx1, my1 = min(x0 + w, ctx.fx + ctx.frame.w), min(y0 + h, ctx.fy + ctx.frame.h)
    ww, wh = mx1 - mx0, my1 - my0
    g, P, L = window_layers(ctx, s, mx0 - ctx.fx, my0 - ctx.fy, ww, wh)
    gw, ps_w, ex, pw = terrain_grids(ctx, s, g)
    need = max(pw, int(min_pad))
    pb = next((b for b in GPU_PAD if b >= need), GPU_PAD[-1])
    src = s.get("dem_source", "fabdem")
    dem_key = json.dumps([gkey(gw), pb, src])
    masks = np.zeros((3, wh, ww, 4), np.uint8)
    for i, name in enumerate(LAYERS):
        m = L[name]
        if m is None:
            m = np.ones((g.h, g.w), np.float32) if name == "slab_t" else np.zeros((g.h, g.w), np.float32)
        if name == "slab_s":
            m = m / 1.25                    # up to 1.15: scaled to fit a byte
        masks[i // 4, ..., i % 4] = np.round(np.clip(m[P:P + wh, P:P + ww], 0, 1) * 255)
    arrays = [("masks", masks), ("overlay", _matte(ctx, s, x0, y0, w, h))]
    header = dict(w=w, h=h, frame=[mx0 - x0, my0 - y0, ww, wh], P=P, g=[g.w, g.h], gw=[gw.w, gw.h], ps_w=ps_w,
                  pb=pb, dem_key=dem_key, layers=LAYERS, has={k: L[k] is not None for k in LAYERS},
                  stats={k: ctx.stats[k] for k in ("hmax", "hmax_frame", "quantiles", "boost", "ps_ref", "relief")},
                  info=dict(info(ctx, s), sample=sm["name"]))
    if have_dem != dem_key:
        big = dem_padded(gw, pb, src, True, progress)
        header["hmax_dem"] = float(np.nanmax(big))
        arrays.append(("dem", np.ascontiguousarray(big, np.float32)))
    else:
        header["dem_reused"] = True
    return header, arrays


def locate(sel, user, lon, lat):
    s = merged(user)
    ctx = get_ctx(sel, s)
    px, py = ctx.to_page(lon, lat)
    return float(px) / ctx.W, float(py) / ctx.H
