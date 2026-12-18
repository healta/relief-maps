"""Prepare Bulgaria's vector layers in BGS2005 / CCS2005 (EPSG:7801) and cache them.

Inputs (data/raw/bulgaria):
  NUTS_RG_01M_2024_4326_LEVL_3.geojson   Eurostat GISCO NUTS 2024, 1:1 million (28 BG provinces = NUTS 3)
  osm_rivers.json, osm_lakes.json        OpenStreetMap via src/fetch_osm_water.py
Output: data/prep/bulgaria.pkl with land, sea (12 nautical mile coastal band), lakes, rivers, internal borders, names.
"""
import json
import pickle
from collections import defaultdict
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from shapely import prepared
from shapely.geometry import LineString, Polygon, box, shape
from shapely.ops import linemerge, polygonize, unary_union

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "bulgaria"
OUT = ROOT / "data" / "prep" / "bulgaria.pkl"
CRS = "EPSG:7801"
NM12 = 12 * 1852.0
MIN_RIVER_M = 20e3      # drop rivers whose named total length is shorter
MIN_LAKE_M2 = 0.25e6

NAMES = {"Sofia (stolitsa)": "София-град", "Sofia": "София-област"}

_fwd = Transformer.from_crs(4326, CRS, always_xy=True).transform


def proj(g):
    return shapely.transform(g, lambda c: np.column_stack(_fwd(c[:, 0], c[:, 1])))


def build():
    nuts = json.loads((RAW / "NUTS_RG_01M_2024_4326_LEVL_3.geojson").read_text(encoding="utf-8"))["features"]
    near = box(19.0, 39.0, 32.0, 46.5)
    provinces, neighbours, names = [], [], []
    for f in nuts:
        p = f["properties"]
        g = shape(f["geometry"])
        if p["CNTR_CODE"] == "BG":
            provinces.append(proj(g).buffer(0))
            names.append(NAMES.get(p["NAME_LATN"], p["NUTS_NAME"]))
        elif g.intersects(near):
            neighbours.append(g)
    land = unary_union(provinces)
    others = proj(unary_union(neighbours).intersection(near))

    # internal borders: shared edges between provinces only
    edges = unary_union([g.boundary for g in provinces])
    internal = edges.difference(land.boundary.buffer(30))
    internal = linemerge(internal) if internal.geom_type == "MultiLineString" else internal

    # sea: 12 nautical miles off the coast, between the latitudes where the land borders reach the Black Sea
    lat_ro, lat_tr = 43.74, 41.98
    band = Polygon([(26.5, lat_tr), (31.0, lat_tr), (31.0, lat_ro), (26.5, lat_ro)]).segmentize(0.02)
    sea = land.buffer(NM12, quad_segs=32).intersection(proj(band)).difference(land).difference(others)
    sea = unary_union([p for p in getattr(sea, "geoms", [sea]) if p.area > 5e6])

    # lakes and reservoirs
    lakes = []
    for e in json.loads((RAW / "osm_lakes.json").read_text(encoding="utf-8"))["elements"]:
        try:
            if e["type"] == "way" and len(e.get("geometry", [])) >= 4:
                g = Polygon([(p["lon"], p["lat"]) for p in e["geometry"]])
            elif e["type"] == "relation":
                outer = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                         for m in e.get("members", []) if m.get("role") == "outer" and "geometry" in m]
                inner = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                         for m in e.get("members", []) if m.get("role") == "inner" and "geometry" in m]
                g = unary_union(list(polygonize(unary_union(outer))))
                if inner:
                    g = g.difference(unary_union(list(polygonize(unary_union(inner)))))
            else:
                continue
            g = proj(g.buffer(0))
            if g.area >= MIN_LAKE_M2:
                lakes.append(g)
        except Exception:
            continue
    lakes = unary_union(lakes).intersection(land)

    # rivers: keep the longer named ones; store each river's total length for line width
    ways = json.loads((RAW / "osm_rivers.json").read_text(encoding="utf-8"))["elements"]
    total = defaultdict(float)
    geoms = []
    for e in ways:
        if len(e.get("geometry", [])) < 2:
            continue
        g = proj(LineString([(p["lon"], p["lat"]) for p in e["geometry"]]))
        name = e.get("tags", {}).get("name", "")
        total[name or e["id"]] += g.length
        geoms.append((g, name or e["id"]))
    pl = prepared.prep(land)
    edge = prepared.prep(land.boundary.buffer(1000))
    kept, inside, on_edge = [], defaultdict(float), defaultdict(float)
    for g, key in geoms:
        if total[key] < MIN_RIVER_M or not pl.intersects(g):
            continue
        c = g if pl.contains(g) else g.intersection(land)
        if c.is_empty:
            continue
        kept.append((c, key))
        inside[key] += c.length
        if edge.intersects(c):
            on_edge[key] += c.intersection(land.boundary.buffer(1000)).length
    # border rivers (Danube, Timok, ...) run along the outline; drawn clipped they leave slivers on the edge
    rivers = [(c, "river", total[key]) for c, key in kept if on_edge[key] < 0.4 * inside[key]]

    data = dict(crs=CRS, land=land, sea=sea, lakes=lakes, borders=internal, rivers=rivers,
                territory=unary_union([land, sea]), names=sorted(names))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "wb") as f:
        pickle.dump(data, f)
    return data


def load():
    if not OUT.exists():
        return build()
    with open(OUT, "rb") as f:
        return pickle.load(f)


if __name__ == "__main__":
    import time
    t = time.time()
    d = build()
    print(f"{time.time() - t:.0f}s  land km2 {d['land'].area / 1e6:.0f}  sea km2 {d['sea'].area / 1e6:.0f}  "
          f"lakes km2 {d['lakes'].area / 1e6:.0f}  borders km {d['borders'].length / 1e3:.0f}  rivers {len(d['rivers'])}")
    print(d["territory"].bounds)
    print(" · ".join(d["names"]))
