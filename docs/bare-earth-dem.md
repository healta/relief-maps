# Bare-earth elevation for Europe: replacing Copernicus GLO-30

Checked 2026-12-18. Goal: a digital terrain model (ground, trees and buildings removed) for all of Europe at 30 m or
finer, readable on demand, to stop forest speckle in flat land at 10x exaggeration.

## Summary and recommendation

**Switch the elevation layer to FABDEM V1-2.** It is the only bare-earth model covering the whole app area that
both removes forest texture well and can be read on demand today:

- In two boreal test areas (Estonia, Finland) it came within 1.2–1.7 m RMSE of national LiDAR, against 4.4–4.7 m
  for GLO-30. Its fine-scale roughness fell to LiDAR level or slightly below, meaning a little over-smoothed (see
  *Spot check* below).
- The 10°×10° zip archives store their 1°×1° Cloud-Optimized GeoTIFFs uncompressed, so GDAL reads a single tile
  remotely with `/vsizip//vsicurl/…` and HTTP range requests. I tested this.

Costs:

- **No internal overviews.** Coarse views need full tiles. Cache them and build your own 60–360 m copies. The full
  tiles total 27 GB for core Europe and 55 GB for the app's whole box.
- **Licence CC BY-NC-SA 4.0.** Personal posters are fine. Selling prints needs a commercial licence from Fathom.
- **Coverage holes.** It has the same holes as public GLO-30 (Armenia, Azerbaijan, and the 1° tiles touching them)
  and nothing north of 80°N. Keep a fallback there.

Upgrade where it exists: **Mapterhorn** mosaics national LiDAR terrain models (Estonia 1 m, Finland 2 m, Sweden,
Norway, Denmark, all of Germany, France, Spain, Portugal, Great Britain, Austria, Switzerland and more) on top of
GLO-30. Its licences allow selling prints. Inside that coverage it is far better than any global 30 m model and
shows the real landforms.

It is not a uniform bare-earth source, though. Outside the LiDAR countries it is plain GLO-30 (Lithuania, Belarus,
Ukraine, Russia, Hungary, the Balkans, Greece, Bulgaria, Ireland, Turkey, Caucasus). It ships as Web-Mercator WebP
tiles (Terrarium RGB) with heights rounded to 1 m at zoom ≤ 11. The best result is therefore Mapterhorn inside its LiDAR
coverage and FABDEM outside.

**FathomDEM** is probably the best global 30 m bare-earth model on paper (errors often about half of FABDEM's, less
blocky). But its files sit behind a Zenodo access request, it is CC BY-NC-SA, and it comes as large zip downloads.
I could not inspect the files. It is worth requesting; if granted, it can take FABDEM's role.

**GEDTM30** is the easiest to plug in: one global 30 m COG with overviews, CC BY 4.0, and it also fills Armenia and
Azerbaijan. In the forest tests, however, it kept most of the canopy texture, so it does not solve the speckle
problem. Use it only as a permissively licensed gap-filler. The **EU DTM 30 m** (2020) and **EU-DEM** are not
recommended.

Ranking for this use:

1. FABDEM V1-2 as the single source.
2. Mapterhorn inside its LiDAR coverage, combined with FABDEM elsewhere.
3. FathomDEM, if access is granted (download only).
4. GEDTM30 v1.2.
5. EU DTM v0.3.
6. EU-DEM v1.1, which is a surface model, not a candidate.

## Rendered in the app

The three style-preview samples, each drawn through the app's own renderer, with only the detailed elevation swapped
(overall heights, flat-terrain boost and palette span stay those of Copernicus):
`output\dem_compare\compare_flat.png`, `compare_alps.png`, `compare_coast.png`. They were made with
`scripts\compare_dem.py` (any GeoTIFF or remote COG) and `scripts\fetch_mapterhorn.py` (Mapterhorn tiles to a GeoTIFF).

- **Flat forest (Tartu, ×19.7):** Copernicus is covered in canopy speckle. GEDTM30 keeps most of it. FABDEM removes
  it: the drumlins, valleys and Lake Peipus lowland read as landforms, slightly soft. Mapterhorn (Estonian LiDAR) is
  the cleanest and sharpest; ditches and road embankments show as fine lines.
- **High Alps (Jungfrau, ×2):** all four are nearly the same at poster scale. FABDEM does not blur ridges.
  Mapterhorn (swissALTI3D) is a touch crisper.
- **Coast and karst (Rijeka, ×3):** FABDEM smooths the forested karst plateau (top right). Croatia has no LiDAR in
  Mapterhorn, so it is identical to Copernicus there.

Checked directly (2026-12-18): the FABDEM dataset page states CC BY-NC-SA 4.0. The 10° zip
`N50E020-N60E030_FABDEM_V1-2.zip` is 1.56 GB and the server accepts range requests. A member tile is a 3600×3600
float32 GeoTIFF, deflate-compressed inside a stored (uncompressed) zip member, with no overviews: reading one costs
the whole tile, about 16 MB on average.

What a switch would look like here: FABDEM for the detailed levels (30 and 60 m, used by full-size crops and the
final poster of anything up to a large country), full tiles cached in `data\europe\fabdem\` and our own 60 m copies
made from them. Copernicus stays for the coarse levels (120–360 m from its overviews; canopy is mostly averaged out
there) and for Armenia, Azerbaijan and north of 80°N. First renders of a new area get slower (Estonia at 30 m is about
30 tiles, roughly 0.5 GB). Licence note to show in the credits: FABDEM is non-commercial.

## Comparison

| | FABDEM V1-2 | Mapterhorn | FathomDEM v1-0 | GEDTM30 v1.2 | EU DTM v0.3 | EU-DEM v1.1 |
|---|---|---|---|---|---|---|
| Type | DTM: GLO-30 corrected by random forest | Mosaic: national LiDAR DTMs, else GLO-30 DSM | DTM: GLO-30 corrected by a vision-transformer model | DTM: random-forest fusion of GLO-30, AW3D30 and others | DTM: ensemble ML fusion | DSM (SRTM + ASTER) |
| Grid | 1″ (resampled to 1″×1″ north of 50°N too) | Web Mercator, 512 px tiles; z12 ≈ 19 m at the equator (10 m at 58°N), up to z16–z18 in LiDAR areas | 1″ | 1″ | 30 m, EPSG:3035 | 1″ / 25 m |
| Vertical | EGM2008, float32 m | Terrarium RGB; rounded to 1 m at z ≤ 11, 0.5 m at z12, 0.25 m at z13 | EGM2008, cm | EGM2008, float32 m | EGM2008, int32 dm | EVRS2000 |
| Licence | CC BY-NC-SA 4.0 | per source, CC BY-like; commercial use allowed | CC BY-NC-SA 4.0, access on request | CC BY 4.0 | CC BY 4.0 | free; withdrawn by CLMS |
| Access | 10° zips of 1° COG tiles; remote read works | zxy tile endpoint or PMTiles with range requests | Zenodo, 30° zips, gated | one global COG with overviews | one COG with overviews | download only |
| Size, Europe | 27 GB (34–72°N, 25°W–45°E); 55 GB (app box) | planet z0–12: 356 GB global; LiDAR zooms in Europe: 4.5 TB (read remotely) | unknown | 432 GB global (read remotely) | 11.6 GB | – |
| Forest, flat land | good; slightly over-smoothed and blotchy | LiDAR quality where covered; GLO-30 elsewhere | best of the global models per its paper; not tested here | weak; canopy texture remains | blurred; canopy partly remains | canopy included |
| Gaps in app box | ≥80°N; Armenia, Azerbaijan | none seen | north of 80°N per paper | none seen | no Belarus, Ukraine, Russia, Turkey, Caucasus, Svalbard | EEA39 only |

## Spot check (own test, small)

I read four sources onto a common 1″ grid in two flat, forested boxes:

- east of Tartu, Estonia: lon 26.95–27.25, lat 58.35–58.50;
- Ostrobothnia, Finland: lon 22.52–22.80, lat 63.02–63.13.

The reference was Mapterhorn z12, which in both places is built from the national LiDAR DTM: the Estonian Land Board
1 m DTM and the National Land Survey of Finland 2 m DTM. "Speckle" is the standard deviation of a 4-neighbour
Laplacian in metres; for it, closer to the reference is better.

| | RMSE vs LiDAR, EE | RMSE vs LiDAR, FI | Speckle at 30 m, EE / FI | Speckle at ~240 m (8×8 mean), EE / FI |
|---|---|---|---|---|
| LiDAR (Mapterhorn z12) | – | – | 0.45 / 1.06 | 2.41 / 5.10 |
| Copernicus GLO-30 | 4.67 | 4.41 | 1.64 / 1.77 | 6.68 / 8.75 |
| FABDEM V1-2 | **1.24** | **1.67** | 0.39 / 0.50 | **2.58 / 3.87** |
| GEDTM30 v1.2 | 2.69 | 2.07 | 1.52 / 1.42 | 5.61 / 6.20 |
| EU DTM v0.3 | 1.82 | 1.83 | 0.27 / 0.34 | 2.79 / 4.08 |

Hillshades at 10× exaggeration show the same picture:

- **GLO-30:** forest stands appear as raised blocks.
- **GEDTM30:** looks almost like GLO-30.
- **EU DTM:** soft and mottled.
- **FABDEM:** mostly clean. Some blotches and pits remain, and dotted ridges run along rivers in flat bog.
- **LiDAR:** crisp real landforms. At z12 it shows contour-like terraces in the flattest bog from the 0.5 m height
  rounding; z13 was much better.

A third box in the dense pine forest of Dzūkija, Lithuania, has no LiDAR in Mapterhorn, so the four sources could only
be compared with each other:

- FABDEM lowered the forest by 9.4 m on average and its speckle dropped from 3.07 m to 0.75 m.
- GEDTM30 lowered it by a similar amount, but its speckle stayed at 2.43 m.

An Alpine box around the Lauterbrunnen valley showed no visible damage from FABDEM or GEDTM30 in steep terrain.

Caveats:

- These are three small areas.
- The reference is rounded to 0.5 m.
- FABDEM and FathomDEM were trained on LiDAR from 12 and 30 countries respectively, and I did not check whether
  Estonia or Finland were among them.

## FABDEM V1-2 (University of Bristol / Fathom)

- **What it is:** "Forest And Buildings removed Copernicus DEM": tree and building biases are removed from
  Copernicus GLO-30 with random-forest models. V1-2, released January 2023, uses Copernicus DEM 2021_1, fixes tile
  alignment above 50°N, and switched to COG with DEFLATE and predictor 2
  ([readme](https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/readme.txt),
  [record](https://data.bris.ac.uk/data/dataset/s5hqmjcdj8yo2ibzi9b4ew3sn),
  DOI [10.5523/bris.s5hqmjcdj8yo2ibzi9b4ew3sn](https://doi.org/10.5523/bris.s5hqmjcdj8yo2ibzi9b4ew3sn)).
  V1-1 fixed discontinuities at tile edges in large forests (readme).
- **Method:** Separate random-forest corrections for forests and buildings are trained on LiDAR DTMs from 12
  countries. Inputs include canopy height (GEDI-based; ICESat-2 north of 52°N), tree cover, and settlement and
  population layers. The corrections are subtracted, the two layers are merged by minimum, and then pits are filled,
  an adaptive and a bilateral filter are applied, and a median filter is applied next to water
  ([Hawker et al. 2022, ERL](https://doi.org/10.1088/1748-9326/ac4d4f)).
- **Resolution and datum:** 1 arc-second. North of 50°N it is resampled to a uniform 1″×1″ grid, so tiles are
  3600×3600 but carry no more detail than GLO-30's coarser longitude spacing there. Horizontal WGS84 (EPSG:4326),
  vertical EGM2008 (EPSG:3855) (readme). Files are float32 with nodata −9999, `AREA_OR_POINT=Point`, 256×256 internal
  tiles, and **no overviews** (checked with GDAL 3.12).
- **Coverage:** 60°S–80°N (paper). In the app box (27–82°N, 32°W–70°E) it has 3,385 of GLO-30's 3,501 tiles. Missing
  are every tile at ≥80°N (Franz Josef Land, the northern edge of Svalbard and Nordaustlandet, NE Greenland), plus
  the tiles that public GLO-30 itself lacks (Armenia, Azerbaijan, and neighbouring tiles such as N41E044 with
  Tbilisi). Iceland, Cyprus, the Azores, Madeira, the Canaries, Malta, the Caucasus, the Urals and Novaya Zemlya are
  present ([tile list](https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/FABDEM_v1-2_tiles.geojson)).
- **Licence:** CC BY-NC-SA 4.0. The commercial contact is fabdem@fathom.global. Users must also carry the Copernicus
  notice: "FABDEM is produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH
  2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved"
  ([readme](https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/readme.txt),
  [license.txt](https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/license.txt)). The repository's metadata
  field says "Non-Commercial Government Licence", but the record text, license.txt and the GeoTIFF `LICENCE` tag all
  say CC BY-NC-SA 4.0
  ([API record](https://data.bris.ac.uk/data/api/3/action/package_show?id=s5hqmjcdj8yo2ibzi9b4ew3sn)).
- **Access:**
  - URL pattern: `https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/{zip}/{tile}`. Here `{zip}` is
    `N50E020-N60E030_FABDEM_V1-2.zip` (south-west to north-east corner of the 10° block) and `{tile}` is
    `N58E026_FABDEM_V1-2.tif` (2-digit latitude, 3-digit longitude, south-west corner).
  - The geojson's `tile_name` uses 3-digit latitudes (`N058E026`), but the zip members and the geojson's `file_name`
    field use the 2-digit form.
  - The server (nginx) answers HEAD with `Accept-Ranges: bytes`.
  - The zip members are stored uncompressed (zip method 0, checked in the central directory), so
    `/vsizip//vsicurl/https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/N50E020-N60E030_FABDEM_V1-2.zip/N58E026_FABDEM_V1-2.tif`
    opens in under 1 s and read a 1800×1800 window in about 4 s.
  - A single stream ran at about 2.4 MB/s, against about 5.9 MB/s from the AWS GLO-30 bucket.
- **Size:** 319 GB for the world in 360 zips
  ([API record](https://data.bris.ac.uk/data/api/3/action/package_show?id=s5hqmjcdj8yo2ibzi9b4ew3sn)). From the zip
  central directories:
  - App box: 3,385 tiles, 54.8 GB (58 zips, 66 GB).
  - 34–72°N × 25°W–45°E: 1,659 tiles, 27.1 GB.
  - Tiles average 16 MB (largest 30 MB), which is smaller than the GLO-30 COGs (N58E026: 17.6 MB against 31 MB).
- **Quality:**
  - Against LiDAR, mean absolute error fell from 5.15 m to 2.88 m in forests south of 52°N, from 3.49 m to 2.55 m in
    boreal forest (RMSE 7.73 → 6.66 m), and from 1.61 m to 1.12 m in built-up areas (paper).
  - The paper says the tails of the error distribution stay high under dense canopy. It also notes that the bilateral
    filter trades short-scale variation for edge preservation.
  - The FathomDEM paper describes FABDEM hillshades as over-smoothed with blocky artefacts
    ([Uhe et al. 2025](https://doi.org/10.1088/1748-9326/ada972)). The spot check agrees: it is mostly clean, with
    some blotches and a faint blockiness in Finland.

## Mapterhorn (open terrain tiles)

- **What it is:** Terrain tiles built from a global GLO-30 base plus higher-resolution open national DTMs.
  - Sources are prioritised by resolution: the finest source wins, and gaps are filled from the next.
  - A Gaussian blur is applied along the seams between sources.
  - Lower zooms are 2×2 averages of the zoom above, so in LiDAR countries z0–z12 are downsampled LiDAR.
  ([pipelines README](https://github.com/mapterhorn/mapterhorn/blob/main/pipelines/README.md)).
- **Sources:** 151 in total ([attribution.json](https://download.mapterhorn.com/attribution.json)). The European ones:
  - 1 m or finer: Estonia 1 m ("Elevation data 2021-2024"), Sweden 1 m (CC0), Norway 1 m, Denmark 0.4 m, all 16
    German states 1 m, Austria 1 m, Switzerland (swissALTI3D) 0.5 m, Slovakia 1 m, Slovenia 1 m, Luxembourg 0.5 m,
    Belgium, England and Wales 1 m, Cyprus 1 m.
  - Coarser: Finland 2 m, Netherlands AHN 5 m, Czechia 5 m, Latvia 20 m, Iceland (ÍslandsDEM) 10 m, Faroe 10 m,
    Svalbard 20 m.
  - Partial: Scotland (LiDAR phase 1) 1 m, Portugal 0.5 m, Poland 1 m and 5 m, Romania 0.5 m, Italy (TINITALY 10 m
    plus regional LiDAR).
  - France: RGE ALTI 1 m for metropolitan France plus LiDAR HD 0.5 m. Spain: national 2 m and 5 m DTMs, with 0.5 m
    in part.
  - GLO-30 elsewhere, including Lithuania, Belarus, Ukraine, Russia, Hungary, Croatia, Serbia, Bosnia, Greece,
    Bulgaria, Ireland, Northern Ireland, Turkey and the Caucasus. Yerevan and Baku returned values in my test; I did
    not identify the source used there.
- **Format:**
  - Terrarium-encoded lossless WebP, 512 px tiles ([data access](https://mapterhorn.com/data-access),
    [tilejson](https://tiles.mapterhorn.com/tilejson.json)). Decode with height = R·256 + G + B/256 − 32768.
  - Tile endpoint: `https://tiles.mapterhorn.com/{z}/{x}/{y}.webp`.
  - Bulk: `https://download.mapterhorn.com/planet.pmtiles` (z0–12, 355.6 GB, PMTiles v3, range requests work) and
    regional `6-{x}-{y}.pmtiles` (z13+). For Tartu that is `6-36-19.pmtiles`, 18.0 GB, z13–16
    ([download_urls.json](https://download.mapterhorn.com/download_urls.json), version 0.0.13). European regional
    files total 4.47 TB.
  - Source coverage: `https://download.mapterhorn.com/coverage.pmtiles`.
  - The GDAL 3.12 in this repo's venv does not open the PMTiles as a raster, so reading needs a small custom tile
    reader.
- **Vertical rounding:**
  - Heights are rounded to 1 m at z ≤ 11, 0.5 m at z12, 0.25 m at z13, and so on, giving a minimum representable
    slope of about 1.5° (pipelines README). I confirmed the step sizes by decoding tiles.
  - At 10× exaggeration in bogs this shows as terraces at z11–z12, so read z12–z13 and average down.
- **Licence:** The FAQ says the tiles may be used commercially and non-commercially. Sources are limited to licences
  "similar to CC-BY or … less restrictive", and Mapterhorn adds no licence of its own. There is no rate limiting at
  present, and PMTiles are recommended for bulk use ([FAQ](https://mapterhorn.com/faq)). Attribution means listing
  the sources used ([attribution](https://mapterhorn.com/attribution)).

## FathomDEM v1-0 (Fathom)

- **What it is:** A global 30 m DTM. A hybrid CNN / vision-transformer U-Net predicts the error of Copernicus GLO-30
  per pixel, and a second network removes speckle. Training used LiDAR DTMs from 2,471 1°-tiles in 30 countries.
  Inputs include canopy height, tree cover, building height, a water mask and Sentinel-1. Water keeps the GLO-30
  values ([Uhe et al. 2025, ERL](https://doi.org/10.1088/1748-9326/ada972)).
- **Quality (paper):**
  - Errors are often about half of FABDEM's. RMSE is under 2 m in 15 of 23 land-cover/slope masks, against 4 for
    FABDEM.
  - Hillshade roughness is "much more realistic" than GLO-30 (noisy) or FABDEM (over-smoothed), and FABDEM's blocky
    artefacts are gone.
  - It is weakest on steep slopes and in tall tropical forest.
  - The GEDTM30 paper also found that FathomDEM had the lowest RMSE against independent reference DTMs
    ([Ho et al. 2025](https://doi.org/10.7717/peerj.19673)).
- **Resolution and datum:** 1″ tiles named by south-west corner (e.g. `n45e002.tif`). WGS84 horizontal, EGM2008
  vertical, heights in cm, `AREA_OR_POINT` Point. Packed as 30°×30° zip archives
  ([Zenodo, Eurasia and Africa](https://zenodo.org/records/14511570)). Latitudes from 60°S up; the paper says
  60°S–80°N.
- **Coverage:** East of 30°W, which covers all of Europe except the westernmost Azores, is in the
  [Eurasia and Africa record](https://zenodo.org/records/14511570). West of 30°W is in the
  [Americas record](https://zenodo.org/records/14523356).
- **Licence and access:** CC BY-NC-SA 4.0. Files are restricted: the record is public, but the files need a Zenodo
  login and an access request. Applicants are asked to use an academic e-mail, and commercial users are sent to Fathom
  (Zenodo record page). Fathom sells FathomDEM+, which overlays LiDAR and IfSAR at about 10 m in 29 countries
  ([Fathom](https://www.fathom.global/product/fathomdem-global-terrain-data/)).
- **Not verified:** file sizes, internal tiling and overviews, compression, whether the zips are stored, and whether
  Zenodo access links would allow remote range reads.

## GEDTM30 v1.2 (OpenGeoHub)

- **What it is:** A global 1″ DTM from a global-to-local random forest in 5°×5° tiles. It fuses Copernicus DEM,
  ALOS World3D and object-height models, trained on about 30 billion ICESat-2 ATL08 and GEDI points
  ([abstract, Ho et al. 2025, PeerJ](https://doi.org/10.7717/peerj.19673)).
- **Version:** v1.2, 6 March 2026, "1-arc-sec alignment"; it is the recommended version
  ([Codeberg README](https://codeberg.org/openlandmap/GEDTM30)). The record still carries the line "Use for testing
  purposes only" ([Zenodo v1.2](https://zenodo.org/records/18887460)). The 30 m file's `Last-Modified` header is
  23 Sept 2026.
- **Quality (paper):** RMSE is 27.3% lower than Copernicus where tree cover exceeds 50%, 10.0% lower at 10–50% tree
  cover, and 25.4% lower in built-up areas. Against GNSS stations it gives RMSE 10.69 m, the lowest of the compared
  DTMs.
  - In the spot check, heights moved toward LiDAR (RMSE about halved), but the canopy texture largely stayed.
  - It also has spurious pits: 2,341 pixels below 25 m near Tartu, down to 12.75 m, where LiDAR gives 30–32 m.
- **Format:** One global COG
  ([cog_list.csv](https://codeberg.org/openlandmap/GEDTM30/src/branch/main/metadata/cog_list.csv)):
  `https://s3.opengeohub.org/global/dtm/v1.2/gedtm_rf_m_30m_s_20060101_20151231_go_epsg.4326.3855_v1.2.tif`.
  - 432 GB, 1,296,009 × 540,009 px, EPSG:4326, bounds 180°W–180°E × 65.00125°S–85.00125°N.
  - float32 metres, nodata 3.4028235e38, tag `VERTICAL_DATUM=EGM2008/EPSG:3855`.
  - 2048×2048 blocks, DEFLATE, overviews ×2 … ×1025.
  - Values are metres. The file carries a stale GDAL scale of 0.1; ignore it, because values match GLO-30 and LiDAR
    in metres.
  - The Zenodo files themselves are only 240 m copies.
- **Coverage:** It returned data in Iceland, Svalbard (80.2°N), Cyprus, Armenia, Azerbaijan, Georgia, Turkey,
  European Russia and the Urals.
- **Licence:** CC BY 4.0 ([Zenodo](https://zenodo.org/records/18887460)). It is also served by OpenTopography
  ([news](https://opentopography.org/news/new-machine-learning-derived-digital-terrain-models)).

## OpenGeoHub EU DTM 30 m v0.3 (continental Europe)

- **What it is:** A 2020 ensemble-ML (random forest, Cubist, GLM) terrain model trained on about 9 million GEDI and
  ICESat-2 points. It was fitted against MERIT DEM, AW3D30 (a DSM), GLO-30, EU-DEM, canopy height and tree cover.
  - The published layer `eml_mf` is Gaussian-filtered and stored as decimetres.
  - Its own disclaimer says the output "still shows forest canopy" and is not hydrologically corrected
    ([Zenodo v0.3](https://zenodo.org/records/4724549); disclaimer also in
    [v0.2](https://zenodo.org/records/4483227)).
- **Format:** `https://s3.eu-central-1.wasabisys.com/eumap/dtm/dtm_elev.lowestmode_gedi.eml_mf_30m_0..0cm_2000..2018_eumap_epsg3035_v0.3.tif`
  (also on Zenodo with range support).
  - 11.6 GB, EPSG:3035, 30 m, int32 dm, 1024 blocks, overviews ×2 … ×256.
  - The declared nodata is −9999, but cells outside the coverage hold −99999, which is not masked; overviews near the
    edge contain values around −100000.
- **Coverage:** EU, EFTA, UK, the Balkans, Iceland, Cyprus, Malta, the Azores and the Canaries. Not Belarus, Ukraine,
  Russia, Turkey or Svalbard, and the Caucasus lies outside its extent (sampled).
- **Licence:** CC BY 4.0.
- **Verdict:** Blurred and mottled in the spot check; superseded in practice by GEDTM30.

## EU-DEM v1.1 and other Copernicus land products

- **EU-DEM** is a surface model, a weighted fusion of SRTM and ASTER GDEM at 1″ / 25 m, EVRS2000, covering EEA39
  ([GISCO](https://ec.europa.eu/eurostat/web/gisco/geodata/digital-elevation-model/eu-dem)). CLMS says it "is not
  maintained anymore and is no longer available" and points users to the Copernicus DEM
  ([CLMS](https://land.copernicus.eu/en/products/products-that-are-no-longer-disseminated-on-the-clms-website)).
  It keeps the canopy, so it is no help here.
- **No Copernicus Land Monitoring Service DTM exists.** The 10 m Copernicus WorldDEM is excluded from public
  distribution
  ([GLO-30 licence](https://docs.sentinel-hub.com/api/latest/static/files/data/dem/resources/license/License-COPDEM-30.pdf)).

## Others considered

- **DeltaDTM v1.1:** A 30 m DTM for coastal lowlands only, from GLO-30 corrected with ICESat-2 and GEDI. CC BY 4.0,
  COGs zipped per continent, 36 GB ([4TU](https://data.4tu.nl/datasets/1da2e70f-6c4d-4b03-86bd-b53e789cc629),
  [paper](https://doi.org/10.1038/s41597-024-03091-9)). Not whole-Europe.
- **DiluviumDEM:** A coastal model ([paper](https://doi.org/10.1016/j.rse.2023.113812)). Not whole-Europe; I did not
  check it further.
- **ALOS-based DTM:** I found no open one. AW3D30 is a surface model and serves only as an input to the EU DTM and
  GEDTM30.
- **Commercial:** FathomDEM+ and a FABDEM commercial licence, both from Fathom.

## Licences and posters

- **CC BY-NC-SA 4.0 (FABDEM, FathomDEM):**
  - Personal posters are fine.
  - Sharing them is allowed with attribution, but only non-commercially. "NonCommercial" means "not primarily
    intended for or directed towards commercial advantage or monetary compensation"
    ([legal code](https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode.en)).
  - A poster is arguably adapted material, so a shared poster should carry CC BY-NC-SA too.
  - Selling prints needs a commercial licence from Fathom.
- **CC BY 4.0 (GEDTM30, EU DTM), Mapterhorn sources and GLO-30 itself:** Selling prints is allowed with attribution.
  The GLO-30 licence grants reproduction, distribution and adaptation free of charge and requires its © notice
  ([licence](https://docs.sentinel-hub.com/api/latest/static/files/data/dem/resources/license/License-COPDEM-30.pdf)).
- **Commercial-safe stack:** Mapterhorn alone (LiDAR where present, GLO-30 elsewhere). Outside the LiDAR areas,
  GEDTM30 could replace GLO-30: its heights are closer to the ground, though the texture is similar.

## Not verified

- FathomDEM file sizes, format details and remote readability, because access is gated.
- Whether FABDEM's or FathomDEM's training LiDAR included Estonia or Finland, so the spot check may favour them.
- The source behind Mapterhorn's values in Armenia and Azerbaijan, and the vertical datum Mapterhorn uses for
  national sources. Offsets are expected to be well under 1 m in Estonia and Finland.
- The PeerJ full text of GEDTM30: peerj.com and PMC blocked automated access, so only the abstract was read.
- What changed in the GEDTM30 v1.2 30 m file after its March 2026 release (`Last-Modified` 23 Sept 2026).
