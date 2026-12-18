"""Prepare Estonia's vector layers (L-EST97, EPSG:3301) once and cache them.

Inputs (data/raw, Estonian Land and Spatial Development Board open data):
  maakond_shp/                    counties, land only (big lakes are holes)
  omavalitsus_valispiirini_shp/   municipalities out to the sea border (territory incl. sea and lakes)
  Topo250T_Maaamet_SHP/           generalized 1:250 000 topography (lakes, rivers)
Output: data/prep/estonia.pkl with land, sea, lakes, rivers, internal county borders, county names.
"""
import pickle
from collections import defaultdict
from pathlib import Path

import shapefile
from shapely.geometry import shape, MultiLineString, LineString
from shapely.ops import unary_union, linemerge

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "prep" / "estonia.pkl"
CRS = "EPSG:3301"


def read(path):
    r = shapefile.Reader(str(path), encoding="cp1257")
    return [(shape(s.__geo_interface__), rec.as_dict()) for s, rec in zip(r.shapes(), r.records())]


def build():
    counties = read(RAW / "maakond_shp" / "maakond")
    land = unary_union([g.buffer(0) for g, _ in counties])
    names = sorted(a["MNIMI"].replace(" maakond", "") + "maa" for _, a in counties)

    muni = read(RAW / "omavalitsus_valispiirini_shp" / "omavalitsus_valispiirini")
    by_county = defaultdict(list)
    for g, a in muni:
        by_county[a["MKOOD"]].append(g.buffer(0))
    county_t = {k: unary_union(v) for k, v in by_county.items()}
    territory = unary_union(list(county_t.values()))

    kolvik = read(RAW / "Topo250T_Maaamet_SHP" / "Kolvik")
    water250 = unary_union([g.buffer(0) for g, a in kolvik if a["TYYP"] in ("Seisuveekogu", "Vooluveekogu")])

    # water inside the territory that is not land: the sea, plus the big lakes cut out of the counties
    wet = territory.difference(land)
    big_lakes = wet.intersection(water250.buffer(400))
    sea = wet.difference(big_lakes)
    small_lakes = water250.intersection(land)
    lakes = unary_union([big_lakes, small_lakes])

    # internal county borders: shared edges only (never the coast or the state border), not over the sea
    edges = unary_union([g.boundary for g in county_t.values()])
    internal = edges.difference(territory.boundary.buffer(20))
    internal = internal.intersection(land)   # land only: no lines across Peipus or Võrtsjärv
    internal = linemerge(internal) if internal.geom_type == "MultiLineString" else internal

    # rivers, with each named river's total length (for line width)
    rivers = []
    total = defaultdict(float)
    for g, a in read(RAW / "Topo250T_Maaamet_SHP" / "Vooluvesi"):
        total[a["NIMETUS"]] += g.length
    for g, a in read(RAW / "Topo250T_Maaamet_SHP" / "Vooluvesi"):
        kind = {"Jõgi": "river", "Oja": "stream"}.get(a["TYYP"], "canal")
        clipped = g.intersection(land)
        if not clipped.is_empty:
            rivers.append((clipped, kind, total[a["NIMETUS"]] if a["NIMETUS"] else g.length))

    data = dict(crs=CRS, land=land, sea=sea, lakes=lakes, borders=internal, rivers=rivers,
                territory=territory, names=names)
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
    d = build()
    print("land km2", round(d["land"].area / 1e6), "sea km2", round(d["sea"].area / 1e6),
          "lakes km2", round(d["lakes"].area / 1e6), "border km", round(d["borders"].length / 1e3),
          "rivers", len(d["rivers"]))
    print(d["territory"].bounds)
    print(" · ".join(d["names"]))
