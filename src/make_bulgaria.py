"""Bulgaria in the 01_reference style.

  python src/make_bulgaria.py                  # full size -> output/bulgaria/bulgaria_reference.png
  python src/make_bulgaria.py --preview        # 1800 px JPG
  python src/make_bulgaria.py --ex 2.5         # try another vertical exaggeration (file name gets _ex2.5)
"""
import sys
from dataclasses import replace
from pathlib import Path

import bulgaria_data
import relief
from relief import Style

ROOT = Path(__file__).resolve().parents[1]
TILES = sorted((ROOT / "data" / "raw" / "bulgaria" / "copdem30").glob("Copernicus_DSM_*.tif"))

SOURCE = ("Data source:\nCopernicus Digital Elevation Model GLO-30 (ESA, DLR, Airbus) · provinces: Eurostat GISCO NUTS 2024 "
          "(© EuroGeographics) · rivers and lakes: © OpenStreetMap contributors.")

# the reference's teal plains -> tan mountains, stretched over Bulgaria's 0-2925 m
P_BALKAN = [(0, "#22544a"), (120, "#275a4e"), (260, "#2e6252"), (420, "#43705a"), (560, "#6a7861"),
            (720, "#8f7f69"), (900, "#a68a76"), (1300, "#b69986"), (1900, "#c5a996"), (2500, "#d5bfac"),
            (2925, "#e3d4c5")]

STYLE = Style(name="bulgaria_reference", title="The Provinces of Bulgaria", palette=P_BALKAN,
              exaggeration=2.0, sun_alt=35, sky_radius_m=6000, border_width=0.0009, source=SOURCE,
              river_classes=[(250e3, 1.0), (120e3, 0.8), (60e3, 0.62), (0, 0.48)])


def lines(names, n):
    """Split names into n lines of about equal length, joined with middle dots."""
    total = sum(len(s) + 3 for s in names)
    out, cur, acc = [], [], 0
    for s in names:
        if cur and acc + len(s) / 2 > total * (len(out) + 1) / n:
            out.append(cur)
            cur = []
        cur.append(s)
        acc += len(s) + 3
    out.append(cur)
    return "\n".join(" · ".join(c) for c in out)


def main(argv):
    preview = "--preview" in argv
    layers = bulgaria_data.load()
    layers["max_elev"] = 2925
    st = replace(STYLE, subtitle=lines(layers["names"], 3))
    name = st.name
    if "--ex" in argv:
        st = replace(st, exaggeration=float(argv[argv.index("--ex") + 1]))
        name += f"_ex{st.exaggeration:g}"
    out = ROOT / "output" / "bulgaria"
    if preview:
        relief.render(st, TILES, layers, out / f"{name}_preview.jpg", page_w=1800, work_ss=1.0, dem_name="copdem30_bg")
    else:
        relief.render(st, TILES, layers, out / f"{name}.png", page_w=4800, work_ss=1.5, dem_name="copdem30_bg")


if __name__ == "__main__":
    main(sys.argv[1:])
