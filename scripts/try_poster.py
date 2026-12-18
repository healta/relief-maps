"""Quick engine check: overview + one preview crop for a selection, timings printed."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from euro import poster
sel = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {"items": [{"id": "gadm:BGR", "op": "add"}]}
user = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
out = Path(sys.argv[3] if len(sys.argv) > 3 else "output/try")
out.mkdir(parents=True, exist_ok=True)
log = lambda m, *a: print("   ", m, flush=True)
t = time.time(); im, info = poster.overview(sel, user, log); im.save(out / "overview.png")
print(f"overview {time.time() - t:.1f}s", json.dumps({k: v for k, v in info.items() if k != "subtitle"}, ensure_ascii=False))
for cx, cy in [(0.32, 0.62), (0.5, 0.5)]:
    t = time.time(); im, info = poster.preview(sel, user, cx, cy, 1000, 650, log); im.save(out / f"crop_{cx}_{cy}.png")
    print(f"crop {time.time() - t:.1f}s", info["crop"])
t = time.time(); im, info = poster.preview(sel, dict(user, river_color="#ff0000"), 0.5, 0.5, 1000, 650, log)
print(f"crop after colour-only change {time.time() - t:.1f}s")
