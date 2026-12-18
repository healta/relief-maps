"""Render the Estonia style examples.

  python src/make_examples.py                 # all styles, full size (4800 px wide)
  python src/make_examples.py --preview       # all styles, 1800 px wide, faster
  python src/make_examples.py 01 04           # only styles whose name starts with these
"""
import sys
from dataclasses import replace
from pathlib import Path

import relief
from relief import Style
import estonia_data

ROOT = Path(__file__).resolve().parents[1]
DEM = ROOT / "data" / "raw" / "DTM_25m_eesti.tif"

EST_ORDER = "abcdefghijklmnopqrsšzžtuvwõäöüxy"


def est_key(s):
    return [EST_ORDER.index(ch) if ch in EST_ORDER else ord(ch) for ch in s.lower()]


SOURCE = ("Data source:\nDigital Terrain Model 25 m, county borders and generalized topography 1:250 000 "
          "by the Estonian Land and Spatial Development Board, 2026.")

# teal lowlands -> tan uplands, as in the reference (Copernicus-style hypsometry), in metres
P_REF = [(0, "#22544a"), (20, "#275a4e"), (45, "#2e6252"), (70, "#3b6a56"), (95, "#5a735d"),
         (120, "#857b66"), (145, "#a38975"), (180, "#b59986"), (230, "#c6aa97"), (320, "#dccab8")]
# same colours, stops spread over the land's elevation quantiles: more of the country turns tan
P_QUANT = [(0.0, "#22544a"), (0.12, "#285b4f"), (0.30, "#326553"), (0.48, "#4e6f5a"), (0.62, "#7d7a65"),
           (0.75, "#a08874"), (0.88, "#b39784"), (0.97, "#c6aa97"), (1.0, "#dccab8")]
# Imhof-like: green lowland, yellow-beige, warm brown heights
P_SWISS = [(0, "#6f9c78"), (25, "#8dae80"), (55, "#b4c18c"), (90, "#d2cc98"), (130, "#dcc596"),
           (180, "#d2ad84"), (240, "#c79b78"), (320, "#efe4d6")]
P_MONO = [(0, "#9a9a9a"), (320, "#d8d8d8")]


def styles(names):
    counties = " · ".join(sorted(names, key=est_key))
    half = len(names) // 2 + 1
    srt = sorted(names, key=est_key)
    two_lines = " · ".join(srt[:half]) + "\n" + " · ".join(srt[half:])
    base = Style(palette=P_REF, source=SOURCE)
    return [
        replace(base, name="01_reference", title="The Counties of Estonia", subtitle=two_lines,
                exaggeration=16, sun_alt=32, border_width=0.0009),
        replace(base, name="02_dramatic", title="Eesti", subtitle="Eesti Vabariik · Republic of Estonia",
                palette=P_QUANT, palette_space="quantile", exaggeration=24, sun_alt=26, sun_soft=3,
                sky=0.22, slab=0.0028, slab_color="#1a1a1a", drop_shadow=0.55, border_width=0.0009),
        replace(base, name="03_land_only", title="Estonia", subtitle="Eesti Vabariik", sea=None, border=None,
                streams=True, river_width=0.0006, exaggeration=16),
        replace(base, name="04_light", title="The Counties of Estonia", subtitle=two_lines,
                background="#f2efe9", text="#1c1c1c", subtext="#5c5c5c", finetext="#6f6f6f", rule="#c9c4bb",
                sea="#bfe3f2", lake="#a9d9ef", river="#8ccbe8", coast_rim=0.25, slab=0.002, slab_color="#cfc8bb",
                exaggeration=16, sun_alt=32, border_width=0.0009),
        replace(base, name="05_swiss", title="Eesti", subtitle=counties if len(counties) < 140 else two_lines,
                palette=P_SWISS, sun_tint="#fff1d6", sky_tint="#c9d7ee", sky=0.32, exaggeration=14,
                sea="#a9d3e8", lake="#9fcbe3", river="#7fb8d9", border="#fffaf0", coast_rim=0.2),
        replace(base, name="06_mono", title="The Counties of Estonia", subtitle=two_lines, palette=P_MONO,
                sun_tint="#ffffff", sky_tint="#ffffff", exaggeration=20, sun_alt=30, gamma=1.15,
                sea="#9fd3ec", lake="#9fd3ec", river="#9fd3ec", coast_rim=0.0),
    ]


def main(argv):
    preview = "--preview" in argv
    picks = [a for a in argv if not a.startswith("--")]
    layers = estonia_data.load()
    layers["max_elev"] = 318
    outdir = ROOT / "output" / ("preview" if preview else "examples")
    for st in styles(layers["names"]):
        if picks and not any(st.name.startswith(p) for p in picks):
            continue
        if preview:
            relief.render(st, DEM, layers, outdir / f"{st.name}.jpg", page_w=1800, work_ss=1.0)
        else:
            relief.render(st, DEM, layers, outdir / f"{st.name}.png", page_w=4800, work_ss=1.5)


if __name__ == "__main__":
    main(sys.argv[1:])
