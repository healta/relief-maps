"""Every tweakable setting, with its control type and range. The web page builds its controls from this.

tier: what has to be recomputed when the setting changes
  grid   selection / page geometry (everything)
  light  terrain lighting
  color  colouring only
  vector rivers, lakes, borders, sea, cities
  page   text and legend only
"""
SCHEMA = [
    ("Terrain", [
        dict(key="dem_source", label="Elevation data", type="select", default="fabdem", tier="light",
             options=[["fabdem", "bare earth: FABDEM (trees and buildings removed)"],
                      ["copernicus", "surface: Copernicus GLO-30 (includes trees)"]],
             help="FABDEM is used where the poster shows 30 or 60 m per pixel, coarser views use Copernicus. "
                  "FABDEM is licensed CC BY-NC-SA 4.0: not for selling prints"),
        dict(key="exaggeration", label="Mountain height (vertical exaggeration)", type="range", min=0.2, max=40, step=0.1, default=2.0, scale="log", tier="light"),
        dict(key="auto_exaggeration", label="Boost flat terrain automatically", type="bool", default=True, tier="light",
             help="multiplies the exaggeration by up to 10x when the selection's relief is small (Estonia ≈ 10x, Bulgaria ≈ 1.1x)"),
        dict(key="smooth", label="Smooth terrain", type="range", min=0, max=4, step=0.1, default=0.6, tier="light"),
        dict(key="sun_az", label="Sun direction (°)", type="range", min=0, max=360, step=1, default=315, tier="light"),
        dict(key="sun_alt", label="Sun height (°)", type="range", min=3, max=85, step=1, default=35, tier="light"),
        dict(key="shadows", label="Cast shadows", type="bool", default=True, tier="light"),
        dict(key="sun_soft", label="Shadow softness (°)", type="range", min=0.5, max=20, step=0.5, default=4, tier="light"),
        dict(key="sun", label="Sunlight strength", type="range", min=0, max=2, step=0.05, default=1.0, tier="light"),
        dict(key="sky", label="Sky light (ambient)", type="range", min=0, max=1, step=0.01, default=0.28, tier="light"),
        dict(key="sky_radius_km", label="Valley darkening reach (km)", type="range", min=0.3, max=30, step=0.1, default=3, scale="log", tier="light"),
        dict(key="gamma", label="Shading contrast", type="range", min=0.4, max=2.5, step=0.05, default=1.0, tier="color"),
        dict(key="supersample", label="Render quality (supersampling)", type="select", options=["1", "1.5", "2"], default="1.5", tier="grid"),
    ]),
    ("Colours", [
        dict(key="palette", label="Palette", type="palette", default="reference", tier="color"),
        dict(key="palette_mode", label="Palette spans", type="select", default="relative", tier="color",
             options=[["relative", "0 m to the selection's highest point"], ["absolute", "0 m to a fixed height"],
                      ["quantile", "the selection's elevation quantiles"]]),
        dict(key="palette_top_m", label="Fixed top height (m)", type="range", min=50, max=5000, step=10, default=2900, scale="log", tier="color"),
        dict(key="saturation", label="Saturation", type="range", min=0, max=2, step=0.05, default=1.0, tier="color"),
        dict(key="brightness", label="Brightness", type="range", min=0.4, max=1.8, step=0.02, default=1.0, tier="color"),
        dict(key="sun_tint", label="Sunlight colour", type="color", default="#fff6ea", tier="color"),
        dict(key="sky_tint", label="Shadow (sky) colour", type="color", default="#e8eef5", tier="color"),
    ]),
    ("Water", [
        dict(key="sea", label="Sea", type="select", default="band", tier="grid",
             options=[["band", "coastal band"], ["frame", "fill the frame"], ["none", "none"]]),
        dict(key="sea_band_km", label="Sea band width (km)", type="range", min=1, max=200, step=1, default=22, scale="log", tier="grid"),
        dict(key="sea_color", label="Sea colour", type="color", default="#b2e3f6", tier="vector"),
        dict(key="coast_rim", label="Darker water along coasts", type="range", min=0, max=1, step=0.05, default=0.35, tier="vector"),
        dict(key="lakes", label="Lakes", type="bool", default=True, tier="vector"),
        dict(key="lake_min_km2", label="Smallest lake (km²)", type="range", min=0.01, max=500, step=0.01, default=0.3, scale="log", tier="vector"),
        dict(key="lake_color", label="Lake colour", type="color", default="#b2e3f6", tier="vector"),
        dict(key="rivers", label="Rivers", type="bool", default=True, tier="vector"),
        dict(key="river_min_flow", label="Smallest river (mean flow, m³/s)", type="range", min=0.1, max=3000, step=0.1, default=4, scale="log", tier="vector"),
        dict(key="river_color", label="River colour", type="color", default="#9fd8f0", tier="vector"),
        dict(key="river_width_max", label="Widest river (‰ of page width)", type="range", min=0, max=6, step=0.05, default=1.2, tier="vector"),
        dict(key="river_width_min", label="Narrowest river (‰ of page width)", type="range", min=0, max=3, step=0.05, default=0.22, tier="vector"),
        dict(key="river_width_curve", label="Width growth with flow (curve)", type="range", min=0.2, max=3, step=0.05, default=1.0, tier="vector"),
        dict(key="river_fade", label="Fade small rivers", type="range", min=0, max=1, step=0.05, default=0.45, tier="vector"),
        dict(key="river_smooth", label="River smoothing", type="range", min=0, max=5, step=1, default=3, tier="vector"),
        dict(key="river_edge", label="Hide rivers that run along the outer border", type="bool", default=True, tier="vector"),
    ]),
    ("Borders", [
        dict(key="borders", label="Internal borders", type="select", default="auto", tier="vector",
             options=[["auto", "automatic (a country's regions, or between the selected items)"],
                      ["items", "between the selected items"], ["countries", "countries"], ["admin1", "regions (level 1)"],
                      ["admin2", "subregions (level 2)"], ["none", "none"]]),
        dict(key="border_color", label="Border colour", type="color", default="#ffffff", tier="vector"),
        dict(key="border_width", label="Border width (‰)", type="range", min=0.1, max=5, step=0.05, default=0.9, tier="vector"),
        dict(key="border_opacity", label="Border opacity", type="range", min=0, max=1, step=0.05, default=1.0, tier="vector"),
        dict(key="outline", label="Outline around the selection", type="bool", default=False, tier="vector"),
        dict(key="outline_color", label="Outline colour", type="color", default="#ffffff", tier="vector"),
        dict(key="outline_width", label="Outline width (‰)", type="range", min=0.1, max=6, step=0.05, default=1.0, tier="vector"),
        dict(key="clip_to_land", label="Historical and drawn shapes follow today's coast", type="bool", default=True, tier="grid"),
        dict(key="island_km", label="…and take in whole islands within (km)", type="range", min=0, max=30, step=0.5, default=10, tier="grid",
             help="historical borders are coarse, so offshore islands often fall just outside them"),
        dict(key="neighbours", label="Show surrounding land", type="bool", default=False, tier="vector"),
        dict(key="neighbours_opacity", label="Surrounding land strength", type="range", min=0, max=1, step=0.05, default=0.35, tier="vector"),
        dict(key="neighbours_saturation", label="Surrounding land saturation", type="range", min=0, max=1, step=0.05, default=0.15, tier="vector"),
    ]),
    ("Cities", [
        dict(key="cities", label="Cities", type="bool", default=False, tier="vector"),
        dict(key="city_min_pop", label="Smallest city (population)", type="range", min=1000, max=5000000, step=1000, default=100000, scale="log", tier="vector"),
        dict(key="city_max", label="At most this many cities", type="range", min=1, max=400, step=1, default=40, tier="vector"),
        dict(key="city_dot", label="Dot size (‰)", type="range", min=0, max=6, step=0.1, default=1.6, tier="vector"),
        dict(key="city_label", label="Label size (‰)", type="range", min=0, max=20, step=0.1, default=6.5, tier="vector"),
        dict(key="city_color", label="City colour", type="color", default="#ffffff", tier="vector"),
        dict(key="city_halo", label="Label halo", type="bool", default=True, tier="vector"),
        dict(key="city_halo_color", label="Halo colour", type="color", default="#242424", tier="vector"),
        dict(key="capitals", label="Mark capitals", type="bool", default=True, tier="vector"),
    ]),
    ("Page", [
        dict(key="page_width", label="Image width (px)", type="range", min=800, max=16000, step=100, default=4800, tier="grid"),
        dict(key="page_aspect", label="Page shape", type="select", default="auto", tier="grid",
             options=[["auto", "fit the map"], ["0.707", "portrait 1:√2 (A-series)"], ["1.414", "landscape √2:1"],
                      ["1", "square"], ["0.8", "portrait 4:5"], ["1.25", "landscape 5:4"], ["0.667", "portrait 2:3"],
                      ["1.5", "landscape 3:2"], ["1.778", "landscape 16:9"]]),
        dict(key="margin", label="Margin (% of width)", type="range", min=0, max=15, step=0.5, default=4.5, tier="grid"),
        dict(key="projection", label="Projection", type="select", default="local", tier="grid",
             options=[["local", "local, equal-area (north up)"], ["conformal", "local, conformal (north up)"],
                      ["europe", "ETRS89 Europe LAEA (tilted, like the reference)"]]),
        dict(key="title", label="Title (empty = automatic)", type="text", default="", tier="grid"),
        dict(key="subtitle", label="Subtitle (empty = automatic, one line per line)", type="textarea", default="", tier="grid"),
        dict(key="subtitle_auto", label="Automatic subtitle lists", type="select", default="auto", tier="grid",
             options=[["auto", "automatic (regions of one country, members of a group, else the items)"],
                      ["items", "the selected items"], ["members", "members of a selected group"],
                      ["regions", "regions one level down (native names)"], ["none", "nothing"]]),
        dict(key="title_size", label="Title size (% of width)", type="range", min=0, max=10, step=0.1, default=4.7, tier="grid"),
        dict(key="subtitle_size", label="Subtitle size (% of width)", type="range", min=0, max=4, step=0.05, default=1.45, tier="grid"),
        dict(key="background", label="Background", type="color", default="#242424", tier="vector"),
        dict(key="text", label="Title colour", type="color", default="#ffffff", tier="page"),
        dict(key="subtext", label="Subtitle colour", type="color", default="#b8b8b8", tier="page"),
        dict(key="finetext", label="Small text colour", type="color", default="#9a9a9a", tier="page"),
        dict(key="legend", label="Elevation legend", type="bool", default=True, tier="grid"),
        dict(key="scalebar", label="Scale bar", type="bool", default=True, tier="page"),
        dict(key="credits", label="Data credits", type="bool", default=True, tier="grid"),
    ]),
    ("Extras", [
        dict(key="slab", label="Raised edge thickness (‰)", type="range", min=0, max=10, step=0.1, default=0, tier="vector"),
        dict(key="slab_color", label="Raised edge colour", type="color", default="#161616", tier="vector"),
        dict(key="drop_shadow", label="Shadow under the land", type="range", min=0, max=1, step=0.05, default=0, tier="vector"),
    ]),
]

CONTROLS = {c["key"]: c for _, cs in SCHEMA for c in cs}
DEFAULTS = {k: c["default"] for k, c in CONTROLS.items()}

# palettes: stops as (fraction of the palette span, colour)
PALETTES = {
    "reference": [(0, "#22544a"), (0.041, "#275a4e"), (0.089, "#2e6252"), (0.144, "#43705a"), (0.191, "#6a7861"),
                  (0.246, "#8f7f69"), (0.308, "#a68a76"), (0.444, "#b69986"), (0.65, "#c5a996"), (0.855, "#d5bfac"),
                  (1, "#e3d4c5")],
    "reference (more tan)": [(0, "#22544a"), (0.12, "#285b4f"), (0.30, "#326553"), (0.48, "#4e6f5a"), (0.62, "#7d7a65"),
                             (0.75, "#a08874"), (0.88, "#b39784"), (0.97, "#c6aa97"), (1, "#dccab8")],
    "swiss": [(0, "#6f9c78"), (0.08, "#8dae80"), (0.17, "#b4c18c"), (0.28, "#d2cc98"), (0.41, "#dcc596"),
              (0.56, "#d2ad84"), (0.75, "#c79b78"), (1, "#efe4d6")],
    "atlas": [(0, "#4f8a5b"), (0.1, "#7aa564"), (0.22, "#c4c47a"), (0.38, "#d9b26a"), (0.55, "#b9814f"),
              (0.75, "#8f6a52"), (0.9, "#c8bcb2"), (1, "#ffffff")],
    "alpine": [(0, "#3e6b48"), (0.25, "#6f8f5a"), (0.45, "#9c9a72"), (0.62, "#8c7b6a"), (0.8, "#b8b0a8"), (1, "#ffffff")],
    "desert": [(0, "#b98d5e"), (0.3, "#d1a978"), (0.6, "#e2c49a"), (1, "#f4e7d2")],
    "glacier": [(0, "#5d7d93"), (0.3, "#8fb0c4"), (0.6, "#c8dbe6"), (1, "#ffffff")],
    "night": [(0, "#0d2233"), (0.3, "#1d4a63"), (0.6, "#3f8aa6"), (1, "#bfe9f5")],
    "sepia": [(0, "#5b4636"), (0.4, "#8c7259"), (0.75, "#bfa684"), (1, "#efe2cc")],
    "mono": [(0, "#9a9a9a"), (1, "#d8d8d8")],
    "mono dark": [(0, "#3a3a3a"), (1, "#8a8a8a")],
}

# style presets: settings that differ from the defaults
STYLE_PRESETS = {
    "Reference (dark, teal to tan)": {},
    "Dramatic (more tan, raised edge)": dict(palette="reference (more tan)", palette_mode="quantile", exaggeration=3.0,
                                              sun_alt=26, sun_soft=3, sky=0.22, slab=2.8, drop_shadow=0.55, border_width=0.8),
    "Light paper": dict(background="#f2efe9", text="#1c1c1c", subtext="#5c5c5c", finetext="#6f6f6f",
                        sea_color="#bfe3f2", lake_color="#a9d9ef", river_color="#8ccbe8", coast_rim=0.25, slab=2.0,
                        slab_color="#cfc8bb", city_color="#1c1c1c", city_halo_color="#f2efe9"),
    "Swiss": dict(palette="swiss", sun_tint="#fff1d6", sky_tint="#c9d7ee", sky=0.32, sea_color="#a9d3e8",
                  lake_color="#9fcbe3", river_color="#7fb8d9", border_color="#fffaf0", coast_rim=0.2),
    "Monochrome": dict(palette="mono", sun_tint="#ffffff", sky_tint="#ffffff", sun_alt=30, gamma=1.15,
                       sea_color="#9fd3ec", lake_color="#9fd3ec", river_color="#9fd3ec", coast_rim=0),
    "Atlas": dict(palette="atlas", background="#f4f1ea", text="#222222", subtext="#555555", finetext="#777777",
                  sea_color="#cfe6f2", lake_color="#b8dcef", river_color="#6fb2dc", border_color="#ffffff",
                  city_color="#222222", city_halo_color="#f4f1ea", coast_rim=0.15),
    "Night": dict(palette="night", background="#070d14", text="#e6f3ff", subtext="#7f9bb3", finetext="#5f7a90",
                  sea_color="#0f2a3d", lake_color="#1d5a7a", river_color="#4fb3d9", border_color="#9fd8f0",
                  border_width=0.6, sun_tint="#dfefff", sky_tint="#7fa6c9", coast_rim=0, city_color="#ffe9b0",
                  city_halo_color="#070d14"),
}


def merged(user):
    s = dict(DEFAULTS)
    for k, v in (user or {}).items():
        if k in CONTROLS or k == "palette_stops":
            s[k] = v
    return s


def tier_key(s, tiers):
    """Stable string of the settings belonging to the given tiers (for caching)."""
    keys = sorted(k for k, c in CONTROLS.items() if c["tier"] in tiers)
    out = {k: s.get(k) for k in keys}
    if "color" in tiers:
        out["palette_stops"] = s.get("palette_stops")
    return repr(out)
