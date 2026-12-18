"""Preset borders: index of everything selectable, and turning a preset id into its geometry (EPSG:4326).

Categories
  Countries, Regions (level 1), Subregions (level 2), Districts (level 3, search only)   GADM 4.1
  Country groups, Islands & peninsulas, Historical & cultural regions                    unions of GADM units
  Mountains & landscapes                                                                  Natural Earth
  States 1886–2019                                                                        CShapes 2.0
  States before 1886                                                                      historical-basemaps
Ids: gadm:<GID>, group:<key>, ne:<n>, cshapes:<n>, hist:<year>:<n>
"""
import json
import re
import threading
import unicodedata
from functools import lru_cache

import numpy as np
import pyogrio
import shapely
from shapely.geometry import box, shape
from shapely.ops import unary_union

from . import config as C
from .groups import CURATED, NATIVE_COUNTRY

EUROPE = box(*C.EUROPE_BOX)
CAT_ORDER = ["Countries", "Country groups", "Regions (level 1)", "Subregions (level 2)", "Districts (level 3)",
             "Islands & peninsulas", "Historical & cultural regions", "Mountains & landscapes",
             "States 1886–2019", "States before 1886"]
LEVEL_CAT = {0: "Countries", 1: "Regions (level 1)", 2: "Subregions (level 2)", 3: "Districts (level 3)"}
SHAPES = C.INDEX_DIR / "shapes.gpkg"
_lock = threading.RLock()


_SPECIAL = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "ß": "ss", "đ": "d", "Đ": "D",
                          "þ": "th", "Þ": "Th", "ı": "i", "œ": "oe", "Œ": "OE", "ð": "d"})


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").translate(_SPECIAL)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def fix_text(v):
    if not isinstance(v, str) or v in ("NA", "?") or not v.strip():
        return ""
    if "Ã" in v or "Â" in v:
        try:
            v = v.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    v = _BROKEN.get(v, v)        # names whose second byte GADM lost, so the repair above cannot work
    return v.strip()


_BROKEN = {"Ãstfold": "Østfold"}


def _km2(geoms):
    b = shapely.bounds(geoms)
    lat = np.radians((b[:, 1] + b[:, 3]) / 2)
    return shapely.area(geoms) * 111.32 ** 2 * np.cos(lat)


def _entry(id_, name, cat, sub="", native="", bbox=None, km2=0.0, extra=None):
    e = {"id": id_, "name": name, "cat": cat, "sub": sub, "bbox": [round(float(v), 3) for v in bbox], "km2": round(float(km2))}
    if native and native != name:
        e["native"] = native
    if extra:
        e.update(extra)
    return e


# ----------------------------------------------------------------------------- build

def build(log=print):
    C.INDEX_DIR.mkdir(parents=True, exist_ok=True)
    entries, l3 = [], []
    names_by_iso = {}
    for path in sorted(C.GADM_DIR.glob("gadm41_*.gpkg")):
        iso = path.stem.split("_")[1]
        layers = [l[0] for l in pyogrio.list_layers(path)]
        child_names = {}        # GID_k -> NAME_k as written on child rows (fills 'NA' names)
        for lvl in range(1, 4):
            if f"ADM_ADM_{lvl + 1}" in layers:
                d = pyogrio.read_dataframe(path, layer=f"ADM_ADM_{lvl + 1}", read_geometry=False,
                                           columns=[f"GID_{k}" for k in range(1, lvl + 1)] + [f"NAME_{k}" for k in range(1, lvl + 1)])
                for k in range(1, lvl + 1):
                    for g, n in zip(d[f"GID_{k}"], d[f"NAME_{k}"]):
                        if fix_text(n):
                            child_names.setdefault(g, fix_text(n))
        for lvl in range(0, 4):
            lyr = f"ADM_ADM_{lvl}"
            if lyr not in layers:
                break
            df = pyogrio.read_dataframe(path, layer=lyr)
            geoms = shapely.intersection(np.asarray(df.geometry.values), EUROPE)
            keep = ~shapely.is_empty(geoms)
            if not keep.any():
                continue
            df, geoms = df[keep], geoms[keep]
            bounds, km2 = shapely.bounds(geoms), _km2(geoms)
            for i, (_, r) in enumerate(df.iterrows()):
                if lvl == 0:
                    gid, name, sub = r["GID_0"], r["COUNTRY"], ""
                    native = NATIVE_COUNTRY.get(gid, "")
                    names_by_iso[iso] = name
                else:
                    gid = r[f"GID_{lvl}"]
                    if not fix_text(gid):
                        continue
                    etype = fix_text(r.get(f"ENGTYPE_{lvl}"))
                    name = fix_text(r[f"NAME_{lvl}"]) or child_names.get(gid) or fix_text(r.get(f"VARNAME_{lvl}")).split("|")[0] \
                        or f"Unnamed {etype.lower() or 'unit'} {gid}"
                    native = fix_text(r.get(f"NL_NAME_{lvl}")).split("|")[0]
                    pn = [fix_text(r[f"NAME_{k}"]) or child_names.get(r[f"GID_{k}"], "") for k in range(lvl - 1, 0, -1)]
                    parent = ", ".join([x for x in pn if x] + [fix_text(r["COUNTRY"])])
                    sub = f"{etype} · {parent}".strip(" ·")
                e = _entry(f"gadm:{gid}", name, LEVEL_CAT[lvl], sub, native, bounds[i], km2[i],
                           {"iso": iso, "grp": fix_text(r["COUNTRY"]) if lvl else ""})
                (l3 if lvl == 3 else entries).append(e)
        log(f"  gadm {iso}: {sum(1 for e in entries if e.get('iso') == iso)} + {sum(1 for e in l3 if e.get('iso') == iso)} l3")

    # other sources -> one GeoPackage with a key column, read back by key
    rows = []
    for n, f in enumerate(json.loads((C.HIST_DIR / "ne_10m_geography_regions_polys.geojson").read_text("utf-8"))["features"]):
        p, g = f["properties"], shape(f["geometry"])
        c = g.centroid
        if p["FEATURECLA"] in ("Desert",) or not g.intersects(EUROPE):
            continue
        if p["REGION"] != "Europe" and not (p["FEATURECLA"] == "Continent" and p["NAME"] == "EUROPE") \
                and not (24 <= c.x <= 50 and 35.5 <= c.y <= 45):
            continue
        name = p.get("NAME_EN") or p["NAME"]
        rows.append(("ne:%d" % n, name, "Mountains & landscapes", p["FEATURECLA"].replace("Range/mtn", "Mountain range")
                     .replace("Pen/cape", "Peninsula"), g.intersection(EUROPE)))
    for n, f in enumerate(json.loads((C.HIST_DIR / "CShapes-2.0.geojson").read_text("utf-8"))["features"]):
        p, g = f["properties"], shape(f["geometry"])
        if not g.is_valid:
            g = g.buffer(0)
        c = g.representative_point()
        if not EUROPE.contains(c) or (c.y < 36 and c.x > 0) or (c.x > 44 and c.y < 42):
            continue
        end = "2019" if p["gweyear"] >= 2019 else str(p["gweyear"])
        rows.append(("cshapes:%d" % n, p["cntry_name"], "States 1886–2019", f"{p['gwsyear']}–{end}", g.intersection(EUROPE)))
    for path in sorted((C.HIST_DIR / "basemaps").glob("world_*.geojson")):
        tag = path.stem[6:]
        year = -int(tag[2:]) if tag.startswith("bc") else int(tag)
        label = f"{-year} BC" if year < 0 else f"{year}"
        merged = {}
        for f in json.loads(path.read_text("utf-8"))["features"]:
            name = fix_text((f["properties"].get("NAME") or ""))
            if not name or not f.get("geometry"):
                continue
            g = shape(f["geometry"])
            if not g.is_valid:
                g = g.buffer(0)
            merged.setdefault(name, []).append(g)
        for n, (name, gs) in enumerate(sorted(merged.items())):
            g = unary_union(gs)
            c = g.representative_point()
            if not EUROPE.contains(c) or (c.y < 36 and c.x > -6) or (c.x > 44 and c.y < 42):
                continue
            if g.area < 0.05:          # tiny polities and towns
                continue
            rows.append((f"hist:{tag}:{n}", name, "States before 1886", label, g.intersection(EUROPE)))
    import geopandas as gpd
    gdf = gpd.GeoDataFrame({"key": [r[0] for r in rows], "name": [r[1] for r in rows]},
                           geometry=[r[4] for r in rows], crs="EPSG:4326")
    if SHAPES.exists():
        SHAPES.unlink()
    pyogrio.write_dataframe(gdf, SHAPES, layer="shapes")
    geoms = np.array([r[4] for r in rows], dtype=object)
    bounds, km2 = shapely.bounds(geoms), _km2(geoms)
    for i, r in enumerate(rows):
        grp = {"States 1886–2019": r[1], "States before 1886": r[3]}.get(r[2], "")
        if r[2] == "Mountains & landscapes":
            grp = r[3]
        entries.append(_entry(r[0], r[1], r[2], r[3], "", bounds[i], km2[i], {"grp": grp}))
    log(f"  other sources: {len(rows)}")

    # curated unions of GADM units
    by_name = {}
    for e in entries:
        if e["id"].startswith("gadm:"):
            by_name.setdefault((e["iso"], e["cat"], norm(e["name"])), e["id"])
    for cat, key, name, sub, members in CURATED:
        ids = []
        for m in members:
            op, ref = ("sub", m[1:]) if m.startswith("-") else ("add", m)
            if ":" in ref:                       # ISO:level:name
                iso, lvl, nm = ref.split(":", 2)
                gid = by_name.get((iso, LEVEL_CAT[int(lvl)], norm(nm)))
                if gid is None:   # loose match: name starts with
                    cands = [v for (i2, c2, n2), v in by_name.items()
                             if i2 == iso and c2 == LEVEL_CAT[int(lvl)] and n2.startswith(norm(nm))]
                    gid = cands[0] if cands else None
                if gid is None:
                    log(f"  ! {name}: no {ref}")
                    continue
            else:
                gid = f"gadm:{ref}"
                if not (C.GADM_DIR / f"gadm41_{ref}.gpkg").exists():
                    continue
            ids.append([op, gid])
        if not ids:
            continue
        bbs = np.array([next(e["bbox"] for e in entries if e["id"] == g) for op, g in ids if op == "add"])
        bb = [bbs[:, 0].min(), bbs[:, 1].min(), bbs[:, 2].max(), bbs[:, 3].max()]
        area = sum(next(e["km2"] for e in entries if e["id"] == g) for op, g in ids if op == "add")
        entries.append(_entry(f"group:{key}", name, cat, sub, "", bb, area, {"members": ids}))

    order = {c: i for i, c in enumerate(CAT_ORDER)}
    entries.sort(key=lambda e: (order[e["cat"]], e.get("sort", 0), e["name"]))
    (C.INDEX_DIR / "catalog.json").write_text(json.dumps(entries, ensure_ascii=False), "utf-8")
    (C.INDEX_DIR / "catalog_l3.json").write_text(json.dumps(l3, ensure_ascii=False), "utf-8")
    log(f"catalog: {len(entries)} entries, {len(l3)} level-3 districts")
    return entries


# ----------------------------------------------------------------------------- lookup

@lru_cache(1)
def catalog():
    return json.loads((C.INDEX_DIR / "catalog.json").read_text("utf-8"))


@lru_cache(1)
def catalog_l3():
    return json.loads((C.INDEX_DIR / "catalog_l3.json").read_text("utf-8"))


@lru_cache(1)
def by_id():
    d = {e["id"]: e for e in catalog()}
    return d


def entry(id_):
    e = by_id().get(id_)
    if e is None and id_.startswith("gadm:") and id_.count(".") == 3:
        e = next((x for x in catalog_l3() if x["id"] == id_), None)
    return e


def search(q, limit=200):
    nq = norm(q)
    if not nq:
        return []
    out = []
    for e in catalog() + catalog_l3():
        if nq in norm(e["name"]) or (e.get("native") and nq in norm(e["native"])) or q.lower() in e.get("native", "").lower():
            out.append(e)
            if len(out) >= limit:
                break
    return out


def _one(geoms):
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        return shapely.Polygon()
    return geoms[0] if len(geoms) == 1 else shapely.union_all(geoms)


def _clip_europe(g):
    b = g.bounds
    E = C.EUROPE_BOX
    if b[0] >= E[0] and b[1] >= E[1] and b[2] <= E[2] and b[3] <= E[3]:
        return g
    return shapely.clip_by_rect(g, *E)


@lru_cache(24)
def geometry(id_):
    """Full-detail geometry (EPSG:4326, clipped to the Europe box) of a preset."""
    kind, _, rest = id_.partition(":")
    with _lock:
        if kind == "gadm":
            lvl = rest.count(".")
            df = pyogrio.read_dataframe(C.GADM_DIR / f"gadm41_{rest[:3]}.gpkg", layer=f"ADM_ADM_{lvl}",
                                        where=f"GID_{lvl} = '{rest}'", columns=[])
            g = _one(list(df.geometry.values))
        elif kind == "group":
            e = entry(id_)
            add = [geometry(gid) for op, gid in e["members"] if op == "add"]
            sub = [geometry(gid) for op, gid in e["members"] if op == "sub"]
            g = shapely.union_all(add)
            if sub:
                g = g.difference(shapely.union_all(sub))
            return g
        else:
            df = pyogrio.read_dataframe(SHAPES, layer="shapes", where=f"key = '{id_}'", columns=[])
            g = _one(list(df.geometry.values))
    return _clip_europe(g)


@lru_cache(64)
def country_l0(iso):
    df = pyogrio.read_dataframe(C.GADM_DIR / f"gadm41_{iso}.gpkg", layer="ADM_ADM_0", columns=[])
    return unary_union(list(df.geometry.values)).intersection(EUROPE)


def countries_in(bbox):
    """ISO codes of countries whose bbox meets bbox (lon0, lat0, lon1, lat1)."""
    out = []
    for e in catalog():
        if e["cat"] == "Countries":
            b = e["bbox"]
            if b[0] <= bbox[2] and b[2] >= bbox[0] and b[1] <= bbox[3] and b[3] >= bbox[1]:
                out.append(e["iso"])
    return out


def units(level, bbox):
    """GADM units of a level meeting bbox: list of (gid, name, geometry)."""
    out = []
    for iso in countries_in(bbox):
        if level == 0:
            out.append((iso, iso, country_l0(iso)))
            continue
        path = C.GADM_DIR / f"gadm41_{iso}.gpkg"
        if f"ADM_ADM_{level}" not in [l[0] for l in pyogrio.list_layers(path)]:
            out.append((iso, iso, country_l0(iso)))     # country has no such level: use the country
            continue
        df = pyogrio.read_dataframe(path, layer=f"ADM_ADM_{level}", bbox=tuple(bbox), columns=[f"GID_{level}", f"NAME_{level}"])
        for _, r in df.iterrows():
            out.append((r[f"GID_{level}"], r[f"NAME_{level}"], r.geometry))
    return out
