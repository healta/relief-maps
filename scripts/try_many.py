"""Engine checks on several kinds of selection: overview images into output/try/."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from euro import poster
out = Path("output/try"); out.mkdir(parents=True, exist_ok=True)
cases = {
    "yugoslavia": ({"items": [{"id": "group:yugoslavia", "op": "add"}]}, {}),
    "estonia_light_cities": ({"items": [{"id": "gadm:EST", "op": "add"}]},
                             {**json.loads(json.dumps(poster.S.STYLE_PRESETS["Light paper"])), "cities": True, "city_min_pop": 20000}),
    "cshapes_austria_hungary": ({"items": [{"id": sys.argv[1] if len(sys.argv) > 1 else "", "op": "add"}]},
                                {"neighbours": True, "page_aspect": "1.414", "projection": "europe"}),
    "drawn_alps": ({"drawn": [{"op": "add", "geometry": {"type": "Polygon", "coordinates": [[[5.5, 44.0], [16.5, 44.0], [16.5, 48.4], [5.5, 48.4], [5.5, 44.0]]]}}]},
                   {"borders": "countries", "cities": True, "city_min_pop": 150000, "sea": "none"}),
}
for name, (sel, user) in cases.items():
    if name.startswith("cshapes") and not sel["items"][0]["id"]:
        continue
    t = time.time()
    try:
        im, info = poster.overview(sel, user)
        im.save(out / f"{name}.png")
        print(f"{name}: {time.time() - t:.1f}s  {info['W']}x{info['H']}  title={info['title']!r}  ex={info['exaggeration']}  sub={info['subtitle'][:2]}", flush=True)
    except Exception as e:
        import traceback; traceback.print_exc()
