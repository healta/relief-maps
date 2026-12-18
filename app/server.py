"""Local web app for Europe relief posters.

    .venv\\Scripts\\python app\\server.py          then open http://127.0.0.1:8790
"""
import base64
import io
import json
import re
import struct
import sys
import threading
import time
import traceback
import unicodedata
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402
import shapely  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from shapely.geometry import mapping  # noqa: E402

from euro import catalog, config as C, dem, poster, settings as S  # noqa: E402

STATIC = ROOT / "app" / "static"
C.OUTPUT.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="Relief posters")
app.add_middleware(GZipMiddleware, minimum_size=2000)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/output", StaticFiles(directory=C.OUTPUT), name="output")

_sample_lock = threading.Lock()     # one style-sample render at a time
_detail_lock = threading.Lock()     # one full-size territory detail at a time
_latest = {"sample": 0, "detail": 0}
_status = {"msg": "", "t": 0.0}     # what the style sample is doing
_jobs = {}
_job_order = []
_job_lock = threading.Lock()
_job_wake = threading.Event()


def status(msg, *_):
    _status.update(msg=str(msg), t=time.time())


def error(e, code=500):
    if isinstance(e, ValueError):
        return JSONResponse({"error": str(e)}, status_code=400)
    traceback.print_exc()
    return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=code)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/schema")
def schema():
    return {"groups": [[g, cs] for g, cs in S.SCHEMA], "palettes": S.PALETTES, "presets": S.STYLE_PRESETS,
            "defaults": S.DEFAULTS, "samples": {k: v["name"] for k, v in poster.SAMPLES.items()}}


_catalog_json = None


def _row(e):
    return [e["id"], e["name"], catalog.CAT_ORDER.index(e["cat"]), e.get("sub", ""), e.get("native", ""),
            e.get("grp", ""), e["km2"], e["bbox"]]


@app.get("/api/catalog")
def get_catalog():
    global _catalog_json
    if _catalog_json is None:
        _catalog_json = json.dumps({"cats": catalog.CAT_ORDER, "items": [_row(e) for e in catalog.catalog()],
                                    "districts": len(catalog.catalog_l3())}, ensure_ascii=False).encode("utf-8")
    return Response(_catalog_json, media_type="application/json")


@app.get("/api/search")
def search(q: str, districts: bool = True):
    nq = catalog.norm(q)
    out = []
    if len(nq) >= 2 and districts:
        for e in catalog.catalog_l3():
            if nq in catalog.norm(e["name"]) or (e.get("native") and q.lower() in e["native"].lower()):
                out.append(_row(e))
                if len(out) >= 150:
                    break
    return {"items": out}


_shape_cache = {}


@app.get("/api/shape")
def shape(id: str):
    if id in _shape_cache:
        return _shape_cache[id]
    e = catalog.entry(id)
    if e is None:
        return JSONResponse({"error": "unknown id"}, status_code=404)
    b = e["bbox"]
    tol = max(b[2] - b[0], b[3] - b[1]) / 1200
    ids = [g for op, g in e["members"] if op == "add"] if id.startswith("group:") else [id]
    subs = [g for op, g in e.get("members", []) if op == "sub"]
    feats = []
    try:
        for gid, op in [(g, "add") for g in ids] + [(g, "sub") for g in subs]:
            g = shapely.simplify(catalog.geometry(gid), tol)
            if not g.is_empty:
                feats.append({"type": "Feature", "properties": {"id": gid, "op": op}, "geometry": mapping(g)})
    except Exception as ex:
        return error(ex)
    res = {"type": "FeatureCollection", "features": feats}
    if len(_shape_cache) > 400:
        _shape_cache.clear()
    _shape_cache[id] = res
    return res


@app.get("/api/status")
def get_status():
    return {"msg": _status["msg"], "age": round(time.time() - _status["t"], 1)}


def _png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


# ----------------------------------------------------------------------------- style preview (fixed sample area)

@app.post("/api/sample")
async def sample(req: Request):
    body = await req.json()
    seq = int(body.get("seq", 0))
    _latest["sample"] = max(_latest["sample"], seq)
    return await _run(lambda: _sample(body, seq))


def _sample(body, seq):
    with _sample_lock:
        if seq < _latest["sample"]:
            return JSONResponse({"stale": True}, status_code=409)
        try:
            t = time.time()
            w, h = min(int(body.get("w", 720)), 1200), min(int(body.get("h", 460)), 800)
            im, info = poster.style_sample(body.get("sample", "coast"), body.get("settings", {}), w, h, status)
            info["seconds"] = round(time.time() - t, 1)
            status("")
            return Response(_png(im), media_type="image/png",
                            headers={"X-Info": json.dumps(info, ensure_ascii=True), "Cache-Control": "no-store"})
        except Exception as e:
            status("")
            return error(e)


@app.post("/api/gpu/sample")
async def gpu_sample(req: Request):
    """The style preview's raw material for the browser's GPU renderer (app/static/gpu.js): a binary blob of
    [uint32 header length][JSON header][arrays as listed in header.sections]."""
    body = await req.json()
    seq = int(body.get("seq", 0))
    _latest["sample"] = max(_latest["sample"], seq)
    return await _run(lambda: _gpu_sample(body, seq))


def _gpu_sample(body, seq):
    with _sample_lock:
        if seq < _latest["sample"]:
            return JSONResponse({"stale": True}, status_code=409)
        try:
            t = time.time()
            w, h = min(int(body.get("w", 720)), 1200), min(int(body.get("h", 460)), 800)
            header, arrays = poster.gpu_sample(body.get("sample", "coast"), body.get("settings", {}), w, h,
                                               body.get("have_dem"), int(body.get("min_pad", 0)), status)
            header["seconds"] = round(time.time() - t, 2)
            status("")
            # "identity" keeps the gzip middleware off: tens of MB of floats on localhost are faster sent raw
            return Response(_pack(header, arrays), media_type="application/octet-stream",
                            headers={"Cache-Control": "no-store", "Content-Encoding": "identity"})
        except Exception as e:
            status("")
            return error(e)


def _pack(header, arrays):
    blobs, sections, off = [], [], 0
    for name, a in arrays:
        b = np.ascontiguousarray(a).tobytes()
        sections.append(dict(name=name, dtype=str(a.dtype), shape=list(a.shape), offset=off, length=len(b)))
        blobs.append(b + b"\0" * (-len(b) % 4))
        off += len(blobs[-1])
    header["sections"] = sections
    hj = json.dumps(header, ensure_ascii=True).encode()
    hj += b" " * (-len(hj) % 4)
    return struct.pack("<I", len(hj)) + hj + b"".join(blobs)


# ----------------------------------------------------------------------------- the selected territory, on request

_terr = {"want": 0, "next": 0, "pending": None,
         "run": {"id": 0, "state": "idle", "msg": "", "started": None, "finished": None},
         "done": None}          # last finished: {"id", "info", "png", "seconds"}
_terr_lock = threading.Lock()
_terr_wake = threading.Event()
_BOOT = uuid.uuid4().hex[:8]        # tells the page whether a processed image is from this server run


@app.post("/api/territory")
async def territory_start(req: Request):
    body = await req.json()
    with _terr_lock:
        _terr["next"] += 1
        rid = _terr["next"]
        _terr["want"] = rid
        _terr["pending"] = {"id": rid, "selection": body["selection"], "settings": body.get("settings", {})}
    _terr_wake.set()
    return {"id": rid, "boot": _BOOT}


@app.post("/api/territory/stop")
def territory_stop():
    with _terr_lock:
        _terr["want"] = -1
        _terr["pending"] = None
    return {"ok": True}


@app.get("/api/territory")
def territory_state():
    r = dict(_terr["run"])
    if r["started"]:
        r["elapsed"] = round((r["finished"] or time.time()) - r["started"], 1)
    d = _terr["done"]
    return {"boot": _BOOT, "run": r, "done": d and {"id": d["id"], "info": d["info"], "seconds": d["seconds"]}}


@app.get("/api/territory/image")
def territory_image(id: int = 0):
    d = _terr["done"]
    if not d:
        return JSONResponse({"error": "nothing processed yet"}, status_code=404)
    return Response(d["png"], media_type="image/png", headers={"Cache-Control": "no-store"})


def territory_worker():
    while True:
        _terr_wake.wait()
        _terr_wake.clear()
        while True:
            with _terr_lock:
                req, _terr["pending"] = _terr["pending"], None
            if not req:
                break
            rid = req["id"]
            run = {"id": rid, "state": "running", "msg": "starting", "started": time.time(), "finished": None}
            _terr["run"] = run

            def prog(msg, *_, rid=rid, run=run):
                if _terr["want"] != rid:
                    raise dem.Cancelled()
                run["msg"] = str(msg)
            prog.stop = lambda rid=rid: _terr["want"] != rid
            try:
                im, info = poster.overview(req["selection"], req["settings"], prog)
                info["ov_size"] = list(im.size)
                _terr["done"] = {"id": rid, "info": info, "png": _png(im),
                                 "seconds": round(time.time() - run["started"], 1)}
                run.update(state="done", msg="", finished=time.time())
            except dem.Cancelled:
                run.update(state="stopped", msg="stopped", finished=time.time())
            except Exception as e:
                traceback.print_exc()
                run.update(state="error", msg=f"{type(e).__name__}: {e}", finished=time.time())


@app.post("/api/detail")
async def detail(req: Request):
    """A piece of the selected territory's poster at full size (centred on page fraction cx, cy)."""
    body = await req.json()
    seq = int(body.get("seq", 0))
    _latest["detail"] = max(_latest["detail"], seq)
    return await _run(lambda: _detail(body, seq))


def _detail(body, seq):
    with _detail_lock:
        if seq < _latest["detail"]:
            return JSONResponse({"stale": True}, status_code=409)
        try:
            t = time.time()
            im, info = poster.preview(body["selection"], body.get("settings", {}), float(body.get("cx", 0.5)),
                                      float(body.get("cy", 0.5)), min(int(body.get("w", 900)), 1800),
                                      min(int(body.get("h", 600)), 1200))
            info["seconds"] = round(time.time() - t, 1)
            return Response(_png(im), media_type="image/png",
                            headers={"X-Info": json.dumps(info, ensure_ascii=True), "Cache-Control": "no-store"})
        except Exception as e:
            return error(e)


@app.post("/api/locate")
async def locate(req: Request):
    body = await req.json()
    try:
        cx, cy = await _run(lambda: poster.locate(body["selection"], body.get("settings", {}),
                                                  float(body["lon"]), float(body["lat"])))
        return {"cx": cx, "cy": cy}
    except Exception as e:
        return error(e)


async def _run(fn):
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(fn)


# ----------------------------------------------------------------------------- render jobs

def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()[:60] or "poster"


@app.post("/api/render")
async def render(req: Request):
    body = await req.json()
    jid = uuid.uuid4().hex[:10]
    job = dict(id=jid, state="queued", msg="waiting", progress=0.0, file=None, created=time.time(),
               started=None, finished=None, selection=body["selection"], settings=body.get("settings", {}))
    with _job_lock:
        _jobs[jid] = job
        _job_order.insert(0, jid)
    _job_wake.set()
    return {"id": jid}


def _job_view(j):
    out = {k: j[k] for k in ("id", "state", "msg", "progress", "file", "created", "started", "finished")}
    out["title"] = j.get("title", "")
    out["size"] = j.get("size")
    if j["started"]:
        out["elapsed"] = round((j["finished"] or time.time()) - j["started"])
    return out


@app.get("/api/jobs")
def jobs():
    with _job_lock:
        return {"jobs": [_job_view(_jobs[i]) for i in _job_order[:20]]}


@app.get("/api/outputs")
def outputs():
    files = sorted(C.OUTPUT.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    return {"files": [{"name": p.name, "mb": round(p.stat().st_size / 1e6, 1), "time": p.stat().st_mtime}
                      for p in files[:50]]}


def worker():
    while True:
        _job_wake.wait()
        _job_wake.clear()
        while True:
            with _job_lock:
                todo = [i for i in reversed(_job_order) if _jobs[i]["state"] == "queued"]
            if not todo:
                break
            j = _jobs[todo[0]]
            j.update(state="running", started=time.time(), msg="preparing")

            def prog(msg, frac=None, j=j):
                j["msg"] = str(msg)
                if frac is not None:
                    j["progress"] = round(float(frac), 3)
            try:
                s = S.merged(j["settings"])
                ctx = poster.get_ctx(j["selection"], s, prog)
                j["title"] = ctx.title
                j["size"] = [ctx.W, ctx.H]
                name = f"{slug(ctx.title)}_{ctx.W}px_{time.strftime('%Y%m%d_%H%M%S')}.png"
                poster.render_full(j["selection"], j["settings"], C.OUTPUT / name, prog)
                j.update(state="done", msg="done", progress=1.0, file=name, finished=time.time())
            except Exception as e:
                traceback.print_exc()
                j.update(state="error", msg=f"{type(e).__name__}: {e}", finished=time.time())


def warm_up():
    """Draw the default style sample once, so the page's first preview is quick."""
    try:
        poster.style_sample("coast", {}, 720, 460, status)
    except Exception:
        traceback.print_exc()
    status("")


threading.Thread(target=worker, daemon=True).start()
threading.Thread(target=territory_worker, daemon=True).start()
threading.Thread(target=warm_up, daemon=True).start()

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    port = int(args[0]) if args else 8790
    url = f"http://127.0.0.1:{port}"
    print(f"Relief posters: {url}   (Ctrl+C stops it)", flush=True)
    if "--open" in sys.argv:
        import webbrowser
        threading.Timer(1.5, webbrowser.open, (url,)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
