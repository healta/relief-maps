"""Build the preset index (data/europe/index). Run after setup_data.py."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from euro import catalog
t = time.time()
catalog.build(log=lambda *a: print(*a, flush=True))
print(f"{time.time() - t:.0f} s")
