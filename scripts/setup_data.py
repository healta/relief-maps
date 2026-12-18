"""One-time downloads for the Europe poster app. Resumable: anything already there is skipped.

  .venv\\Scripts\\python scripts\\setup_data.py

Elevation tiles are NOT downloaded here: the app fetches Copernicus and FABDEM tiles on demand and caches them.
"""
import json
import shutil
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from euro import config as C  # noqa: E402

UA = {"User-Agent": "relief-maps/0.1"}


def fetch(url, dest, quiet=False):
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        tmp.replace(dest)
        if not quiet:
            print("  got", dest.name, f"{dest.stat().st_size / 1e6:.1f} MB", flush=True)
        return True
    except Exception as e:
        tmp.unlink(missing_ok=True)
        print("  missing", url, str(e)[:80], flush=True)
        return False


def gadm():
    print("GADM 4.1 countries", flush=True)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda iso: fetch(C.GADM_URL.format(iso=iso), C.GADM_DIR / f"gadm41_{iso}.gpkg"), C.COUNTRIES))
    print("GADM 4.1 neighbouring countries (land only)", flush=True)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda iso: fetch(C.GADM_URL.format(iso=iso), C.GADM_DIR / "context" / f"gadm41_{iso}.gpkg"),
                    C.CONTEXT_COUNTRIES))


def hydro():
    import pyogrio
    box = C.EUROPE_BOX
    C.HYDRO_DIR.mkdir(parents=True, exist_ok=True)
    rivers = C.HYDRO_DIR / "rivers.gpkg"
    if not rivers.exists():
        print("HydroRIVERS (Europe)", flush=True)
        z = C.HYDRO_DIR / "HydroRIVERS_v10_eu_shp.zip"
        fetch(C.HYDRORIVERS_URL, z)
        src = f"/vsizip/{z.as_posix()}/HydroRIVERS_v10_eu_shp/HydroRIVERS_v10_eu.shp"
        df = pyogrio.read_dataframe(src, bbox=box, columns=["HYRIV_ID", "NEXT_DOWN", "MAIN_RIV", "LENGTH_KM",
                                                            "UPLAND_SKM", "DIS_AV_CMS", "ORD_STRA", "ORD_FLOW"])
        pyogrio.write_dataframe(df, rivers, layer="rivers", spatial_index=True)
        print("  rivers:", len(df), flush=True)
        z.unlink()
    lakes = C.HYDRO_DIR / "lakes.gpkg"
    if not lakes.exists():
        print("HydroLAKES (global download, Europe kept)", flush=True)
        z = C.HYDRO_DIR / "HydroLAKES_polys_v10_shp.zip"
        fetch(C.HYDROLAKES_URL, z)
        src = f"/vsizip/{z.as_posix()}/HydroLAKES_polys_v10_shp/HydroLAKES_polys_v10.shp"
        df = pyogrio.read_dataframe(src, bbox=box, columns=["Hylak_id", "Lake_name", "Lake_type", "Lake_area",
                                                            "Country"])
        pyogrio.write_dataframe(df, lakes, layer="lakes", spatial_index=True)
        print("  lakes:", len(df), flush=True)
        z.unlink()


def geonames():
    out = C.DATA / "cities1000.txt"
    if out.exists():
        return
    print("GeoNames cities", flush=True)
    z = C.DATA / "cities1000.zip"
    fetch(C.GEONAMES_URL, z)
    with zipfile.ZipFile(z) as zf:
        zf.extract("cities1000.txt", C.DATA)
    z.unlink()


def historical():
    print("historical borders", flush=True)
    fetch(C.CSHAPES_URL, C.HIST_DIR / "CShapes-2.0.geojson")
    fetch(C.NE_REGIONS_URL, C.HIST_DIR / "ne_10m_geography_regions_polys.geojson")
    req = urllib.request.Request("https://api.github.com/repos/aourednik/historical-basemaps/contents/geojson",
                                 headers=UA)
    names = [x["name"] for x in json.loads(urllib.request.urlopen(req, timeout=60).read())
             if x["name"].startswith("world_") and x["name"].endswith(".geojson")]

    def year(n):
        s = n[6:-8]
        return -int(s[2:]) if s.startswith("bc") else int(s)

    keep = [n for n in names if -3000 <= year(n) < 1886]   # CShapes covers 1886 onwards
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda n: fetch(C.HISTORICAL_URL.format(name=n), C.HIST_DIR / "basemaps" / n, quiet=True), keep))
    print("  historical-basemaps files:", len(list((C.HIST_DIR / "basemaps").glob("*.geojson"))), flush=True)


def dem_index():
    fetch(C.COPDEM_BUCKET + "/tileList.txt", C.DATA / "copdem30_tiles.txt")
    fetch("https://copernicus-dem-90m.s3.amazonaws.com/tileList.txt", C.DATA / "copdem90_tiles.txt")


def fabdem_index():
    """FABDEM's tile list: one line per 1-degree tile, 'N58E026 N50E020-N60E030_FABDEM_V1-2.zip'."""
    out = C.DATA / "fabdem_tiles.txt"
    if out.exists():
        return
    req = urllib.request.Request(C.FABDEM_URL + "/FABDEM_v1-2_tiles.geojson", headers=UA)
    with urllib.request.urlopen(req, timeout=300) as r:
        feats = json.load(r)["features"]
    # tile_name has a 3-digit latitude (N058E026); the zip members have 2 digits (N58E026_FABDEM_V1-2.tif)
    t = [f["properties"] for f in feats]
    lines = sorted(f"{p['tile_name'][0]}{p['tile_name'][2:]} {p['zipfile_name']}" for p in t)
    out.write_text("\n".join(lines) + "\n")
    print("  FABDEM tiles:", len(lines), flush=True)


def vendor():
    v = C.ROOT / "app" / "static" / "vendor"
    files = {
        "leaflet/leaflet.js": "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",
        "leaflet/leaflet.css": "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
        "leaflet/images/layers.png": "https://unpkg.com/leaflet@1.9.4/dist/images/layers.png",
        "leaflet/images/marker-icon.png": "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
        "leaflet/images/marker-shadow.png": "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
        "geoman/leaflet-geoman.js": "https://unpkg.com/@geoman-io/leaflet-geoman-free@2.17.0/dist/leaflet-geoman.js",
        "geoman/leaflet-geoman.css": "https://unpkg.com/@geoman-io/leaflet-geoman-free@2.17.0/dist/leaflet-geoman.css",
    }
    for rel, url in files.items():
        fetch(url, v / rel, quiet=True)
    print("vendor files:", sum(1 for _ in v.rglob("*.*")), flush=True)


if __name__ == "__main__":
    steps = sys.argv[1:] or ["vendor", "dem_index", "fabdem_index", "geonames", "historical", "gadm", "hydro"]
    for s in steps:
        globals()[s]()
    print("done", flush=True)
