# relief-maps: shaded relief posters

Poster-style shaded relief maps in the manner of "The Lands of Former Yugoslavia" (`reference/yugoslavia.webp`, kept
locally only, not in the repository): dark page, hypsometric tint (teal lowlands → tan uplands), ray-traced relief,
flat pale-blue water, white internal borders, title + subtitle on top, small legend and data credit bottom left.

## Setting up from a fresh clone

The repository holds the code only. The data (borders, rivers, cities, historical borders: about 2 GB) is downloaded
once; elevation tiles are fetched later, as maps need them.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\setup_data.py     # one-time downloads, resumable
.venv\Scripts\python scripts\build_index.py    # the preset index, about 2 min
.\start.ps1
```

The examples in "Estonia" and "Bulgaria" below need their own downloads (`data\raw\`), which `setup_data.py` does not
fetch.

## The poster app (all of Europe)

```powershell
.\start.ps1                                   # opens http://127.0.0.1:8790 in your browser; Ctrl+C stops it
.venv\Scripts\python app\server.py 8790        # the same without opening the browser
```

**Left, borders.** Pick any number of presets; each row in the selection has a +/− toggle (add or cut out) and ×.

| Category | Count | From |
|---|---|---|
| Countries | 58 | GADM 4.1 level 0 |
| Country groups | 32 | curated: Former Yugoslavia, Czechoslovakia, Benelux, Baltics, Nordics, EU-27, Iberia, British Isles, mainland Spain… |
| Regions (level 1) | 921 | GADM: provinces, counties, Länder, voivodeships… |
| Subregions (level 2) | 11,884 | GADM |
| Districts (level 3) | 33,243 | GADM; found with the search box only |
| Islands & peninsulas | 26 | curated from GADM units (England, Sicily, Crete, Jutland, Crimea…) |
| Historical & cultural regions | 26 | curated from GADM units (Transylvania, Bohemia, Tyrol, Dalmatia, Banat, Lapland…) |
| Mountains & landscapes | 106 | Natural Earth geography regions (Alps, Carpathians, Pyrenees, plains…) |
| States 1886–2019 | 136 | CShapes 2.0, each state with its border periods (Austria-Hungary 1886–1908 and 1908–1918, Yugoslavia 1920–1991…) |
| States before 1886 | 1,100 | historical-basemaps, in 43 snapshots from 3000 BC to 1880 |

Drawn shapes: the rectangle, polygon and circle tools on the map add (or, with *subtract* ticked, cut out) your own area.
Historical and drawn shapes follow today's coastline, and pick up whole islands lying within 10 km of them
(the historical outlines are coarse).

**Bottom left, style preview.** A small piece (up to 720 × 460 px, at full size) of a fixed sample area, drawn by your
graphics card (WebGL2, `app\static\gpu.js`). The server sends the sample's elevation and its shapes (land, sea, rivers,
lakes, borders, cities and text) once; the page then redraws with the poster's own formulas in about 5–30 ms, so sliders
update while you drag. Live without the server: everything under Terrain except elevation data and render quality, all of
Colours, and the colours, strengths and opacities of sea, coast shading, lakes, rivers, borders, outline, neighbours,
background, extruded edge and drop shadow. Settings that change shapes (widths, which rivers or lakes, border level, sea
band, cities…) fetch new layers, about 0.2–1 s; the old picture stays up meanwhile. A very low sun needs elevation
from further away and fetches it once. The GPU picture matches the server's own render to within 1–2 levels out of 255
(checked on all three samples with many settings). Browsers without WebGL2 get the server-drawn picture instead (about
0.5 s for colours, 1–2 s for lighting). It never waits for your territory. Three samples to pick from:
coast and mountains (Rijeka and Kvarner, Croatia), high Alps (Jungfrau and Lake Thun) and flat land with lakes
(Tartu and Lake Peipus, Estonia). Each uses its own heights for the flat-terrain boost and the palette span, so pick
the one most like your territory. Page-layout settings (title, margins, aspect) don't change the sample; page width
does, as it sets the scale.

**Bottom right, your territory.** Drawn only when you press **Process territory**: the whole poster at 1000 px.
Bulgaria or Brittany take about 5–10 s, Norway about 25 s, more the first time an area's elevation is downloaded;
**Stop** abandons it. If you change the selection or a setting afterwards, it says so, and the button turns blue
again. Click the poster, or the map, to see that spot at full size (exactly the pixels the final PNG will have there);
**← Whole poster** goes back.

**Right, 75 settings** in seven groups, every one a slider, toggle, list or colour; double-click a label to reset it,
changed ones are bold. Seven starting looks (Reference, Dramatic, Light paper, Swiss, Monochrome, Atlas, Night) and
11 palettes, with an editor for the colour stops.

- Terrain: elevation data (bare-earth FABDEM or surface Copernicus), mountain height (vertical exaggeration, with an automatic boost for flat countries), smoothing, sun direction and
  height, cast shadows and their softness, sunlight and sky-light strength, valley darkening reach, contrast, render quality
- Colours: palette, what it spans (0 m to the selection's top, a fixed height, or by quantile), saturation, brightness,
  sunlight and shadow tints
- Water: sea as a coastal band (with median lines against neighbours), a full frame or none, band width, sea colour, darker
  water along coasts; lakes and their minimum size; rivers by minimum flow, colour, widest and thinnest line, width curve,
  fade of small rivers, smoothing, hiding rivers along the outer border
- Borders: auto / between the picked items / countries / regions / subregions / none, colour, width, opacity, outline,
  coast-following, neighbouring countries greyed out around the selection
- Cities: on/off, minimum population, how many, dot, label, colour, halo, capitals marked
- Page: width (800–16,000 px), aspect, margins, projection (local equal-area, local conformal, or Europe LAEA),
  title, subtitle (auto: the units in their own languages), text sizes and colours, legend, scale bar, credits
- Extras: raised edge (slab), drop shadow

**Generate poster** queues the full render and links the PNG in the header when done
(`output\posters\<title>_<width>px_<time>.png`, plus a `.json` with the selection and settings next to it).
Bulgaria at 3,000 px took 66 s; time grows with the pixel count. **Save…** / **Load…** store a selection and its settings as JSON.

### Data: one source per layer, all of Europe

| Layer | Source | Detail |
|---|---|---|
| Elevation | FABDEM V1-2 (University of Bristol / Fathom): Copernicus DEM GLO-30 with trees and buildings removed, cut on demand out of Bristol's archives. Coarse views: Copernicus GLO-30 itself (ESA / DLR / Airbus), from the free AWS copy | 30 m bare earth up to 80°N; Copernicus at 120 m and coarser, and GLO-90 where neither has a tile (Armenia, Azerbaijan) |
| Borders | GADM 4.1 | down to municipality level |
| Rivers, lakes | HydroSHEDS: HydroRIVERS (835,000 river reaches with mean flow), HydroLAKES (138,600 lakes) | rivers from about 10 km² catchment; lakes from 0.1 km² |
| Cities | GeoNames cities1000 | every place over 1,000 people |
| Historical | CShapes 2.0 (1886–2019), historical-basemaps (before 1886) | |
| Landscapes | Natural Earth 1:10m geography regions | |

The elevation detail follows the poster: the app reads the coarsest copy of the 30 m data that still has a sample for
every pixel (30, 60, 120, 240 or 360 m), so a whole-country preview stays quick and a big print of a small area uses the
full 30 m tiles.

- **30 and 60 m (full-size views and final posters up to about Bulgaria's size at 4,800 px): FABDEM**, a bare-earth model.
  The Copernicus data is a surface model: it includes treetops, which look like grain on flat forested land once the
  terrain is raised 10–20×. FABDEM removes them. Each 1° tile (about 10–30 MB) is cut out of Bristol's 10° zips with
  HTTP range requests, at about 7 MB/s, so the first detailed view of a new country waits for its tiles (Estonia: 23
  tiles, 235 MB, 32 s). Cached in `data\europe\fabdem`; the 60 m copies in `data\europe\dem_ovr\fabx2`.
- **120 m and coarser (territory overviews, big areas): Copernicus**, read from its COG overviews; trees mostly average
  out at that size. The page statistics (highest point, flat-terrain boost, palette span) always come from Copernicus.
- **Elevation data** under Terrain switches the detail back to Copernicus. FABDEM's licence is CC BY-NC-SA 4.0:
  fine for your own posters; selling prints needs a commercial licence from Fathom. The credits line names the source.

Copernicus tiles are cached in `data\europe\dem` (full tiles, up to about 45 MB each) and `data\europe\dem_ovr`
(reduced copies). `docs\bare-earth-dem.md` compares the bare-earth sources that were considered. Downloading everything again: `.venv\Scripts\python scripts\setup_data.py`
(resumable; DEM tiles come later, as maps need them), then `.venv\Scripts\python scripts\build_index.py` (about 2 min).

| File | What it does |
|---|---|
| `app\server.py` | local web server (FastAPI): preset lists, search, outlines, the style sample (as layers for the GPU, `/api/gpu/sample`, or as a picture), territory processing (one at a time, a newer one or Stop cancels it), full-size spots, render queue |
| `app\static\` | the page (`index.html`, `app.js`, `app.css`, and `gpu.js`, the WebGL2 style preview that mirrors the server's lighting, colouring and compositing in `src\euro\poster.py`); Leaflet and Leaflet-Geoman in `vendor\`; the map behind uses OpenStreetMap tiles |
| `src\euro\poster.py` | the engine: page layout, selection masks, sea band, rivers by flow, borders, cities, lighting and colour, tiled full render |
| `src\euro\settings.py` | every setting (range, default, help), the palettes and the starting looks; the page builds its controls from it |
| `src\euro\catalog.py`, `groups.py` | the preset index and the curated groups, islands and historical regions |
| `src\euro\dem.py` | elevation on demand: FABDEM tiles cut from Bristol's zips, Copernicus tiles and overview levels |
| `src\euro\config.py` | paths, source URLs, the country list, credits |
| `scripts\setup_data.py`, `build_index.py` | one-time downloads; the preset index |
| `scripts\try_poster.py`, `try_many.py` | engine checks without the page (images into `output\try\`) |
| `scripts\compare_dem.py`, `fetch_mapterhorn.py` | draw the style samples from another elevation source, to compare (images into `output\dem_compare\`) |
| `docs\bare-earth-dem.md` | research: bare-earth elevation sources for Europe (FABDEM, Mapterhorn, FathomDEM, GEDTM30…) and the rendered comparison |

## Earlier examples

First subject: Estonia, six style examples in `output/examples/` (4800 px wide PNG) and
`output/examples/_contact_sheet.jpg` (all of them side by side).

| Example | What differs |
|---|---|
| `01_reference` | closest to the reference: absolute-metre tint, 16× relief, sun NW 32°, county borders, territorial sea |
| `02_dramatic` | tint spread over the land's elevation quantiles (more tan), 24× relief, low sun 26°, extruded edge + drop shadow |
| `03_land_only` | no sea, no borders, rivers and streams, land floating on the page |
| `04_light` | light paper page, dark text, faint extruded edge |
| `05_swiss` | Imhof-like green → yellow → brown with blue sky light |
| `06_mono` | grey relief, blue water, white borders (shows the most terrain texture) |

Second subject, in the chosen `01_reference` style: **Bulgaria**, `output/bulgaria/bulgaria_reference.png`
(28 provinces named in Cyrillic, palette stretched over 0–2925 m, 2× relief, Black Sea as the 12 nautical mile band).

## Run

```powershell
.venv\Scripts\python src\make_examples.py            # all examples, full size (~1 min each)
.venv\Scripts\python src\make_examples.py --preview  # 1800 px JPGs in output\preview (~20 s each)
.venv\Scripts\python src\make_examples.py 02 05      # only some
.venv\Scripts\python src\contact_sheet.py            # output\examples\_contact_sheet.jpg

.venv\Scripts\python src\make_bulgaria.py             # Bulgaria, full size (~1 min)
.venv\Scripts\python src\make_bulgaria.py --preview   # 1800 px JPG
.venv\Scripts\python src\make_bulgaria.py --ex 3      # try another vertical exaggeration
```

Fresh Bulgaria data (already downloaded): the 28 Copernicus tiles N41–N44 × E022–E028 from
`https://copernicus-dem-30m.s3.amazonaws.com/`, the NUTS file from GISCO, then
`.venv\Scripts\python src\fetch_osm_water.py BG data\raw\bulgaria` and `src\bulgaria_data.py`.

## How it works

| File | What it does |
|---|---|
| `src\relief.py` | the engine. `Style` holds every knob (exaggeration, sun, shadow softness, sky light, palette, colours, line widths, slab, text). `render()` resamples the DEM onto the map grid (1.5× supersampled), lights it, rasterises the vector layers anti-aliased and lays out the page |
| `src\estonia_data.py` | builds Estonia's layers once into `data\prep\estonia.pkl` (~5 min): land, territorial sea, lakes (incl. Estonia's part of Peipus), rivers, internal county borders, county names |
| `src\make_examples.py` | the six example styles |
| `src\bulgaria_data.py` | Bulgaria's layers into `data\prep\bulgaria.pkl` (~7 s), in BGS2005 / CCS2005 (EPSG:7801): provinces, 12 nm sea band, OSM lakes ≥ 0.25 km², OSM rivers ≥ 20 km (border rivers such as the Danube left out), Cyrillic names |
| `src\make_bulgaria.py` | the Bulgaria poster (01_reference style, Balkan palette) |
| `src\fetch_osm_water.py` | rivers and lakes of any country (ISO code) from Overpass, retrying while it is busy |
| `src\contact_sheet.py`, `src\crops.py` | comparison sheet; 1:1 crops for checking detail |

Lighting (numba, all cores): direct sun with soft cast shadows (each pixel ray-marches toward the sun disc),
plus sky light from a 16-direction horizon search (sky-view factor / ambient occlusion). It is normalised so flat
open ground shows exactly the palette colour; sun-facing slopes get brighter, shadowed ones darker.
Each country is drawn in its national projection (Estonia L-EST97 EPSG:3301, Bulgaria EPSG:7801); `load_dem`
reprojects and mosaics any list of DEM tiles onto the map grid.

## Data

Estonia: Estonian Land and Spatial Development Board, open data, 2026.

| Path | Size | What |
|---|---|---|
| `data\raw\DTM_25m_eesti.tif` | 360 MB | whole-country LiDAR terrain model (bare ground), 25 m |
| `data\raw\maakond_shp\` | 8 MB zip | counties (land only; big lakes are holes) |
| `data\raw\omavalitsus_valispiirini_shp\` | 2 MB zip | municipalities out to the sea border → territory incl. sea |
| `data\raw\Topo250T_Maaamet_SHP\` | 30 MB zip | generalized topography 1:250 000 (lakes, rivers) |
| `data\raw\bulgaria\copdem30\` | 1.1 GB | Copernicus DEM GLO-30, 28 one-degree tiles (ESA / DLR / Airbus, free licence) |
| `data\raw\bulgaria\NUTS_RG_01M_2024_4326_LEVL_3.geojson` | 28 MB | Eurostat GISCO NUTS 2024 regions 1:1M (© EuroGeographics), all of Europe |
| `data\raw\bulgaria\osm_rivers.json`, `osm_lakes.json` | 17 MB | OpenStreetMap rivers and lakes of Bulgaria (© OpenStreetMap contributors, ODbL) |
| `fonts\Inter.ttf` | 0.9 MB | Inter variable font (SIL OFL, `fonts\OFL.txt`) |

## Everything this created (for deleting)

Deleting `C:\Programming\relief-maps` removes it all (about 5 GB):

| Path | Size | What |
|---|---|---|
| `data\europe\gadm\` | 1.5 GB | GADM 4.1 for 57 European and 14 neighbouring countries |
| `data\europe\hydro\` | 330 MB | HydroRIVERS and HydroLAKES cut to Europe |
| `data\europe\fabdem\` | 0.4 GB so far, grows | FABDEM tiles fetched by the app (55 GB if every tile in the app's area were fetched); safe to delete |
| `data\europe\dem_ovr\`, `dem\` | 1.2 GB so far, grows | Copernicus tiles and reduced copies fetched by the app; safe to delete, they come back as needed |
| `data\europe\fabdem_tiles.txt`, `copdem*_tiles.txt` | 1 MB | which elevation tiles exist (`setup_data.py fabdem_index`, `dem_index`) |
| `data\europe\historical\` | 83 MB | CShapes and historical-basemaps |
| `data\europe\cities1000.txt` | 31 MB | GeoNames |
| `data\europe\index\` | 22 MB | the preset index (rebuilt by `build_index.py`) |
| `data\raw\` | 1.6 GB | Estonia (0.44) and Bulgaria (1.15) downloads for the earlier examples |
| `data\cache\`, `data\prep\` | 0.4 GB | resampled DEMs and layers for the earlier examples, safe to delete |
| `data\*.log` | small | setup, index and server logs |
| `.venv\` | 0.74 GB | Python packages: numpy, scipy, rasterio, shapely, pyproj, pyshp, numba, matplotlib, pandas, geopandas, pyogrio, fastapi, uvicorn |
| `output\` | 70 MB+ | the posters (`posters\` from the app) |
| `app\static\vendor\` | 0.5 MB | Leaflet 1.9.4 and Leaflet-Geoman 2.17 (MIT) |
| `fonts\`, `reference\` | 1 MB | Inter font (SIL OFL), the reference image |
