"""Rivers and lakes of a country from OpenStreetMap (Overpass), retried until it answers.

  python src/fetch_osm_water.py BG data/raw/bulgaria
writes osm_rivers.json (waterway=river) and osm_lakes.json (lakes, reservoirs, lagoons; ways and relations).
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

URL = "https://overpass-api.de/api/interpreter"
UA = {"User-Agent": "relief-maps/0.1 (shaded relief poster renderer)"}


def overpass(query, tries=12):
    for k in range(tries):
        try:
            req = urllib.request.Request(URL, urllib.parse.urlencode({"data": query}).encode(), headers=UA)
            with urllib.request.urlopen(req, timeout=900) as r:
                d = json.loads(r.read())
            if "elements" in d and not d.get("remark", "").startswith("runtime error"):
                return d
            print("  bad answer:", d.get("remark", "")[:200])
        except Exception as e:
            print("  failed:", str(e)[:150])
        time.sleep(min(30 * (k + 1), 180))
    raise SystemExit("Overpass gave up")


def main(iso, outdir):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    area = f'area["ISO3166-1"="{iso}"][admin_level=2]->.a;'
    jobs = {
        "osm_rivers.json": f'[out:json][timeout:900];{area}way["waterway"="river"](area.a);out tags geom;',
        "osm_lakes.json": (f'[out:json][timeout:900];{area}('
                           'way["natural"="water"]["water"~"^(lake|reservoir|lagoon|oxbow)$"](area.a);'
                           'relation["natural"="water"]["water"~"^(lake|reservoir|lagoon|oxbow)$"](area.a);'
                           'way["landuse"="reservoir"](area.a);relation["landuse"="reservoir"](area.a););'
                           'out geom;'),   # relations need their members, so not 'out tags'
    }
    for name, q in jobs.items():
        if (out / name).exists():
            continue
        print("fetching", name)
        d = overpass(q)
        (out / name).write_text(json.dumps(d), encoding="utf-8")
        print("  ", len(d["elements"]), "elements")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
