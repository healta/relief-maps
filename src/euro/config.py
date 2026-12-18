"""Paths, the Europe extent, the country list and data source URLs for the Europe poster app."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "europe"
GADM_DIR = DATA / "gadm"
HYDRO_DIR = DATA / "hydro"
HIST_DIR = DATA / "historical"
DEM_DIR = DATA / "dem"            # Copernicus GLO-30 full tiles, downloaded on demand
DEM_OVR_DIR = DATA / "dem_ovr"    # their overview levels, fetched on demand (small); also FABDEM's 60 m copies
FABDEM_DIR = DATA / "fabdem"      # FABDEM V1-2 bare-earth tiles (30 m), cut out of Bristol's zips on demand
INDEX_DIR = DATA / "index"
OUTPUT = ROOT / "output" / "posters"
FONT = ROOT / "fonts" / "Inter.ttf"

# lon/lat box the app works in: Azores and Canaries to the Urals, Crete to Svalbard
EUROPE_BOX = (-32.0, 27.0, 70.0, 82.0)

# GADM 4.1 country codes (ISO3, plus GADM's own XKO Kosovo, XNC Northern Cyprus, XAD Akrotiri and Dhekelia)
COUNTRIES = """ALB AND ARM AUT AZE BEL BGR BIH BLR CHE CYP CZE DEU DNK ESP EST FIN FRA FRO GBR GEO GGY GIB GRC
HRV HUN IMN IRL ISL ITA JEY LIE LTU LUX LVA MCO MDA MKD MLT MNE NLD NOR POL PRT ROU RUS SJM SMR SRB SVK SVN SWE
TUR UKR VAT XKO ALA XAD""".split()

# neighbours outside Europe, used only as land (coasts, surrounding terrain), not offered as presets
CONTEXT_COUNTRIES = "MAR DZA TUN LBY EGY ISR PSE LBN SYR JOR IRQ IRN KAZ SAU".split()

GADM_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/gpkg/gadm41_{iso}.gpkg"
HYDRORIVERS_URL = "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_eu_shp.zip"
HYDROLAKES_URL = "https://data.hydrosheds.org/file/hydrolakes/HydroLAKES_polys_v10_shp.zip"
GEONAMES_URL = "https://download.geonames.org/export/dump/cities1000.zip"
CSHAPES_URL = "https://icr.ethz.ch/data/cshapes/CShapes-2.0.geojson"
HISTORICAL_URL = "https://raw.githubusercontent.com/aourednik/historical-basemaps/master/geojson/{name}"
NE_REGIONS_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
                  "ne_10m_geography_regions_polys.geojson")
COPDEM_BUCKET = "https://copernicus-dem-30m.s3.amazonaws.com"
FABDEM_URL = "https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn"   # FABDEM V1-2, CC BY-NC-SA 4.0

CREDITS = {
    "dem": "Elevation: Copernicus DEM GLO-30 (© DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018, "
           "provided under COPERNICUS by the European Union and ESA)",
    "gadm": "borders: GADM 4.1",
    "hydro": "rivers and lakes: HydroSHEDS (HydroRIVERS, HydroLAKES)",
    "geonames": "places: GeoNames",
    "cshapes": "historical borders: CShapes 2.0 (ETH Zürich)",
    "historical": "historical borders: historical-basemaps (A. Ourednik)",
    "ne": "regions: Natural Earth",
}
