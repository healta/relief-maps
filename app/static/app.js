"use strict";
// Relief posters: preset tree, drawing, settings controls, style preview, territory processing, render jobs.

const $ = (s, root = document) => root.querySelector(s);
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v; else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids) if (k !== null && k !== undefined && k !== "") e.append(k instanceof Node ? k : String(k));
  return e;
}
const SPECIAL = { "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "ß": "ss", "đ": "d", "Đ": "D", "ı": "i", "œ": "oe", "þ": "th", "ð": "d" };
const norm = s => (s || "").replace(/[łŁøØæÆßđĐıœþð]/g, c => SPECIAL[c]).normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
const clamp01 = v => Math.min(1, Math.max(0, v));
const fmtKm = v => v >= 1000 ? `${Math.round(v).toLocaleString()} km²` : `${v} km²`;

let SCHEMA, CAT, DEFAULTS, PALETTES, PRESETS;
const entryById = new Map();
const ctlShow = {};
let state = loadState();
let map, selLayer, hoverLayer, cropLayer;
const drawnLayers = new Map();
let sampleInfo = null, terrInfo = null;

function loadState() {
  try {
    const s = JSON.parse(localStorage.getItem("relief-state"));
    if (s && s.sel) return Object.assign({ settings: {}, known: {}, sample: "coast", terr: null, terrDone: null }, s);
  } catch (e) { /* ignore */ }
  return { sel: { items: [], drawn: [] }, settings: {}, known: {}, sample: "coast", terr: null, terrDone: null };
}
function save() { localStorage.setItem("relief-state", JSON.stringify(state)); }
const hasSel = () => state.sel.items.some(i => i.op === "add") || state.sel.drawn.some(d => d.op === "add");
const selPayload = () => ({
  items: state.sel.items.map(({ id, op }) => ({ id, op })),
  drawn: state.sel.drawn.map(d => ({ geometry: d.geometry, op: d.op, name: d.name })),
});
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r;
}

// ----------------------------------------------------------------------------- init

async function init() {
  [SCHEMA, CAT] = await Promise.all([fetch("/api/schema").then(r => r.json()), fetch("/api/catalog").then(r => r.json())]);
  DEFAULTS = SCHEMA.defaults; PALETTES = SCHEMA.palettes; PRESETS = SCHEMA.presets;
  for (const it of CAT.items) entryById.set(it[0], it);
  for (const [id, it] of Object.entries(state.known || {})) entryById.set(id, it);
  buildHeader();
  buildControls();
  buildTree();
  initMap();
  renderSelection();
  drawSelection(true);
  initGpu();
  refreshSample();
  pollTerritory();
  pollJobs();
  let rt;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(refreshSample, 500); });
}

// ----------------------------------------------------------------------------- preset tree and search

function yearOf(label) {
  const m = /(\d+)( BC)?/.exec(label);
  return m ? (m[2] ? -+m[1] : +m[1]) : 0;
}

function buildTree() {
  const tree = $("#tree");
  tree.innerHTML = "";
  const byCat = CAT.cats.map(() => []);
  for (const it of CAT.items) byCat[it[2]].push(it);
  CAT.cats.forEach((cat, ci) => {
    const list = byCat[ci];
    const isDistricts = cat.startsWith("Districts");
    if (!list.length && !isDistricts) return;
    const d = el("details");
    d.append(el("summary", {}, cat + " ", el("span", { class: "count" }, isDistricts ? `${CAT.districts.toLocaleString()} · use search` : list.length.toLocaleString())));
    if (isDistricts) d.append(el("div", { class: "empty" }, "Districts (municipalities, communes…) are found with the search box."));
    d.addEventListener("toggle", () => { if (d.open && !d.dataset.built) { d.dataset.built = 1; fillCat(d, cat, list); } });
    tree.append(d);
  });
}

function fillCat(d, cat, list) {
  if (!list.some(it => it[5])) { list.forEach(it => d.append(itemRow(it))); return; }
  const groups = new Map();
  for (const it of list) {
    const g = it[5] || "Other";
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(it);
  }
  const keys = [...groups.keys()];
  if (cat === "States before 1886") keys.sort((a, b) => yearOf(a) - yearOf(b));
  else keys.sort((a, b) => a.localeCompare(b));
  for (const k of keys) {
    const gd = el("details");
    gd.append(el("summary", {}, k + " ", el("span", { class: "count" }, groups.get(k).length)));
    gd.addEventListener("toggle", () => {
      if (gd.open && !gd.dataset.built) { gd.dataset.built = 1; groups.get(k).forEach(it => gd.append(itemRow(it))); }
    });
    d.append(gd);
  }
}

function itemRow(it, subText) {
  const r = el("div", { class: "item" + (state.sel.items.some(x => x.id === it[0]) ? " on" : ""), "data-id": it[0] });
  const tip = `${it[1]}${it[4] ? " (" + it[4] + ")" : ""}\n${subText || it[3] || ""}\n${fmtKm(it[6])}`;
  const nm = el("span", { class: "nm", title: tip }, it[1], it[4] ? el("span", { class: "nat" }, " " + it[4]) : null);
  const add = el("button", { title: "Add to the selection" }, "+");
  const sub = el("button", { title: "Subtract from the selection" }, "−");
  nm.onclick = () => toggleItem(it);
  add.onclick = () => addItem(it, "add");
  sub.onclick = () => addItem(it, "sub");
  r.onmouseenter = () => hoverShape(it[0]);
  r.onmouseleave = () => hoverShape(null);
  r.append(nm, el("span", { class: "sub", title: subText || it[3] }, subText || it[3]), add, sub);
  return r;
}

let searchTimer, searchSeq = 0;
function onSearch() { clearTimeout(searchTimer); searchTimer = setTimeout(doSearch, 180); }
async function doSearch() {
  const q = $("#search").value.trim();
  const my = ++searchSeq;
  if (!q) { buildTree(); return; }
  const nq = norm(q), ql = q.toLowerCase();
  const res = [];
  for (const it of CAT.items) {
    const n = norm(it[1]);
    const hit = n.includes(nq) || (it[4] && it[4].toLowerCase().includes(ql));
    if (hit) res.push([n === nq ? 0 : n.startsWith(nq) ? 1 : 2, it[2], -it[6], it]);
  }
  res.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
  const tree = $("#tree");
  tree.innerHTML = "";
  tree.append(el("div", { class: "results-head" }, `${res.length.toLocaleString()} presets match` + (res.length > 400 ? " (first 400 shown)" : "")));
  for (const r of res.slice(0, 400)) tree.append(itemRow(r[3], `${CAT.cats[r[3][2]]} · ${r[3][3]}`));
  if (nq.length >= 3) {
    const d = await fetch("/api/search?q=" + encodeURIComponent(q)).then(r => r.json());
    if (my !== searchSeq || !d.items.length) return;
    tree.append(el("div", { class: "results-head" }, `${d.items.length} districts match` + (d.items.length >= 150 ? " (first 150)" : "")));
    for (const it of d.items) { entryById.set(it[0], it); tree.append(itemRow(it, `District · ${it[3]}`)); }
  }
}

// ----------------------------------------------------------------------------- selection

function remember(it) {
  if (!CAT.items.length || it[2] === CAT.cats.indexOf("Districts (level 3)")) { state.known[it[0]] = it; }
  entryById.set(it[0], it);
}
function addItem(it, op) {
  remember(it);
  const ex = state.sel.items.find(x => x.id === it[0]);
  if (ex) ex.op = op; else state.sel.items.push({ id: it[0], op });
  selChanged(state.sel.items.length + state.sel.drawn.length === 1);
}
function toggleItem(it) {
  const i = state.sel.items.findIndex(x => x.id === it[0]);
  if (i >= 0) { state.sel.items.splice(i, 1); selChanged(false); } else addItem(it, "add");
}
function selChanged(fit) {
  save();
  renderSelection();
  drawSelection(fit);
  updateTerr();
}

function renderSelection() {
  const box = $("#sel-list");
  box.innerHTML = "";
  const n = state.sel.items.length + state.sel.drawn.length;
  $("#sel-count").textContent = n ? `(${n})` : "";
  if (!n) box.append(el("div", { class: "empty" }, "Nothing selected. Click a preset below, search, or draw a shape on the map."));
  for (const s of state.sel.items) {
    const it = entryById.get(s.id);
    const opb = el("button", { class: "op " + s.op, title: "Switch between adding and subtracting" }, s.op === "add" ? "+" : "−");
    opb.onclick = () => { s.op = s.op === "add" ? "sub" : "add"; selChanged(false); };
    const nm = el("span", { class: "nm", title: it ? `${CAT.cats[it[2]] || ""} · ${it[3]}` : s.id }, it ? it[1] : s.id,
      it && it[4] ? el("span", { class: "muted" }, " " + it[4]) : null);
    nm.onclick = () => { if (it) map.fitBounds([[it[7][1], it[7][0]], [it[7][3], it[7][2]]]); };
    const x = el("button", { class: "x", title: "Remove" }, "×");
    x.onclick = () => { state.sel.items = state.sel.items.filter(y => y !== s); selChanged(false); };
    box.append(el("div", { class: "sel-row" }, opb, nm, el("span", { class: "muted" }, it ? (CAT.cats[it[2]] || "").replace(/ \(.*\)/, "") : ""), x));
  }
  for (const d of state.sel.drawn) {
    const opb = el("button", { class: "op " + d.op }, d.op === "add" ? "+" : "−");
    opb.onclick = () => { d.op = d.op === "add" ? "sub" : "add"; styleDrawn(d); selChanged(false); };
    const nm = el("span", { class: "nm", title: "Edit it with the map tools" }, d.name);
    nm.onclick = () => { const l = drawnLayers.get(d.id); if (l) map.fitBounds(l.getBounds()); };
    const x = el("button", { class: "x", title: "Remove" }, "×");
    x.onclick = () => removeDrawn(d.id, true);
    box.append(el("div", { class: "sel-row" }, opb, nm, el("span", { class: "muted" }, "drawn"), x));
  }
  document.querySelectorAll("#tree .item").forEach(r => r.classList.toggle("on", state.sel.items.some(x => x.id === r.dataset.id)));
}

// ----------------------------------------------------------------------------- map

const STYLES = {
  add: { color: "#1f5fbf", weight: 1.2, fillColor: "#1f5fbf", fillOpacity: 0.12 },
  sub: { color: "#c0392b", weight: 1.2, dashArray: "4 3", fillColor: "#c0392b", fillOpacity: 0.15 },
  hover: { color: "#ff7a00", weight: 1.5, dashArray: "3 3", fill: false },
};
const shapeCache = new Map();
function getShape(id) {
  if (!shapeCache.has(id)) shapeCache.set(id, fetch("/api/shape?id=" + encodeURIComponent(id)).then(r => r.ok ? r.json() : null).catch(() => null));
  return shapeCache.get(id);
}

function initMap() {
  map = L.map("map", { zoomSnap: 0.25 }).setView([52, 15], 4);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "© OpenStreetMap contributors", maxZoom: 18, className: "basemap",
  }).addTo(map);
  selLayer = L.layerGroup().addTo(map);
  hoverLayer = L.layerGroup().addTo(map);
  cropLayer = L.layerGroup().addTo(map);
  map.pm.addControls({
    position: "topleft", drawMarker: false, drawCircleMarker: false, drawPolyline: false, drawText: false,
    cutPolygon: false, rotateMode: false,
  });
  map.pm.setGlobalOptions({ snappable: false });
  map.on("pm:create", e => {
    let layer = e.layer;
    if (e.shape === "Circle") {
      const poly = L.polygon(circleToPolygon(layer.getLatLng(), layer.getRadius()));
      map.removeLayer(layer);
      layer = poly.addTo(map);
    }
    const n = state.sel.drawn.length + 1;
    const d = { id: "d" + Date.now(), op: document.querySelector("input[name=drawop]:checked").value,
      name: `Drawn shape ${n}`, geometry: layer.toGeoJSON().geometry };
    attachDrawn(layer, d);
    state.sel.drawn.push(d);
    selChanged(false);
  });
  map.on("click", e => {
    if (map.pm.globalDrawModeEnabled() || map.pm.globalEditModeEnabled() || map.pm.globalRemovalModeEnabled() ||
        map.pm.globalDragModeEnabled()) return;
    spotFromMap(e.latlng);
  });
  for (const d of state.sel.drawn) {
    const layer = L.GeoJSON.geometryToLayer({ type: "Feature", geometry: d.geometry }).addTo(map);
    attachDrawn(layer, d);
  }
}

function circleToPolygon(c, r, n = 72) {
  const R = 6371008.8, lat = c.lat * Math.PI / 180, lon = c.lng * Math.PI / 180, d = r / R, out = [];
  for (let i = 0; i < n; i++) {
    const b = 2 * Math.PI * i / n;
    const la = Math.asin(Math.sin(lat) * Math.cos(d) + Math.cos(lat) * Math.sin(d) * Math.cos(b));
    const lo = lon + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(lat), Math.cos(d) - Math.sin(lat) * Math.sin(la));
    out.push([la * 180 / Math.PI, lo * 180 / Math.PI]);
  }
  return out;
}

function attachDrawn(layer, d) {
  drawnLayers.set(d.id, layer);
  styleDrawn(d);
  const upd = () => { d.geometry = layer.toGeoJSON().geometry; selChanged(false); };
  layer.on("pm:edit", upd);
  layer.on("pm:dragend", upd);
  layer.on("pm:remove", () => removeDrawn(d.id, false));
}
function styleDrawn(d) { const l = drawnLayers.get(d.id); if (l && l.setStyle) l.setStyle(STYLES[d.op]); }
function removeDrawn(id, removeLayer) {
  const l = drawnLayers.get(id);
  if (l && removeLayer) map.removeLayer(l);
  drawnLayers.delete(id);
  state.sel.drawn = state.sel.drawn.filter(d => d.id !== id);
  selChanged(false);
}

let drawSeq = 0;
async function drawSelection(fit) {
  const my = ++drawSeq;
  const shapes = await Promise.all(state.sel.items.map(s => getShape(s.id)));
  if (my !== drawSeq) return;
  selLayer.clearLayers();
  state.sel.items.forEach((s, i) => {
    if (!shapes[i]) return;
    L.geoJSON(shapes[i], {
      interactive: false,
      style: f => STYLES[(s.op === "sub") !== (f.properties.op === "sub") ? "sub" : "add"],
    }).addTo(selLayer);
  });
  if (fit) fitSelection();
}
function fitSelection() {
  let b = null;
  for (const s of state.sel.items) {
    const it = entryById.get(s.id);
    if (!it || s.op !== "add") continue;
    const bb = L.latLngBounds([[it[7][1], it[7][0]], [it[7][3], it[7][2]]]);
    b = b ? b.extend(bb) : bb;
  }
  for (const d of state.sel.drawn) { const l = drawnLayers.get(d.id); if (l && d.op === "add") b = b ? b.extend(l.getBounds()) : l.getBounds(); }
  if (b) map.fitBounds(b, { padding: [20, 20] });
}

let hoverTimer;
function hoverShape(id) {
  clearTimeout(hoverTimer);
  hoverLayer.clearLayers();
  if (!id) return;
  hoverTimer = setTimeout(async () => {
    const gj = await getShape(id);
    hoverLayer.clearLayers();
    if (gj) L.geoJSON(gj, { interactive: false, style: STYLES.hover }).addTo(hoverLayer);
  }, 220);
}

function drawCropOnMap(info) {
  cropLayer.clearLayers();
  if (!info || !info.crop_lonlat) return;
  L.polygon(info.crop_lonlat.map(([lo, la]) => [la, lo]), { color: "#ff7a00", weight: 1.5, fill: false, interactive: false }).addTo(cropLayer);
}

async function spotFromMap(latlng) {
  if (!hasSel() || !shownDone) return;          // only once the territory has been processed
  const r = await post("/api/locate", { selection: selPayload(), settings: state.settings, lon: latlng.lng, lat: latlng.lat });
  if (!r.ok) return;
  const d = await r.json();
  if (d.cx >= 0 && d.cx <= 1 && d.cy >= 0 && d.cy <= 1) showDetail(d.cx, d.cy);
}

// ----------------------------------------------------------------------------- settings controls

const val = k => (k in state.settings ? state.settings[k] : DEFAULTS[k]);
function setVal(k, v) {
  if (JSON.stringify(v) === JSON.stringify(DEFAULTS[k])) delete state.settings[k]; else state.settings[k] = v;
  markChanged(k);
  settingsChanged();
}
function markChanged(k) { document.querySelectorAll(`[data-key="${k}"] > label`).forEach(l => l.classList.toggle("changed", k in state.settings)); }
function settingsChanged() { save(); scheduleSample(); updateTerr(); }
function decimals(step) { const s = String(step); return s.includes(".") ? s.split(".")[1].length : 0; }
function roundStep(v, step) { return +(Math.round(v / step) * step).toFixed(decimals(step)); }

function buildControls() {
  const box = $("#controls");
  box.innerHTML = "";
  for (const [gname, ctls] of SCHEMA.groups) {
    const d = el("details", { open: ["Terrain", "Colours", "Water"].includes(gname) });
    d.append(el("summary", {}, gname));
    for (const c of ctls) d.append(c.type === "palette" ? makePalette(c) : makeControl(c));
    box.append(d);
  }
  for (const k of Object.keys(DEFAULTS)) markChanged(k);
}

function makeControl(c) {
  const row = el("div", { class: "ctl" + (c.type === "textarea" ? " wide" : ""), "data-key": c.key });
  const lab = el("label", { title: c.label + (c.help ? "\n" + c.help : "") + "\nDouble-click to reset" }, c.label);
  lab.ondblclick = () => { ctlShow[c.key](DEFAULTS[c.key]); setVal(c.key, DEFAULTS[c.key]); };
  row.append(lab);
  if (c.type === "range") {
    const lg = c.scale === "log";
    const toS = v => 1000 * (lg ? Math.log(v / c.min) / Math.log(c.max / c.min) : (v - c.min) / (c.max - c.min));
    const fromS = s => roundStep(lg ? c.min * Math.pow(c.max / c.min, s / 1000) : c.min + (c.max - c.min) * s / 1000, c.step);
    const r = el("input", { type: "range", min: 0, max: 1000, step: 1 });
    const n = el("input", { type: "number", class: "val", step: c.step, min: c.min, max: c.max });
    const show = v => { r.value = toS(v); n.value = (+v).toFixed(decimals(c.step)); };
    r.oninput = () => { const v = fromS(+r.value); n.value = v.toFixed(decimals(c.step)); setVal(c.key, v); };
    n.onchange = () => { const v = Math.min(c.max, Math.max(c.min, +n.value)); show(v); setVal(c.key, v); };
    show(val(c.key));
    ctlShow[c.key] = show;
    row.append(r, n);
  } else if (c.type === "bool") {
    const b = el("input", { type: "checkbox" });
    b.checked = !!val(c.key);
    b.onchange = () => setVal(c.key, b.checked);
    ctlShow[c.key] = v => { b.checked = !!v; };
    row.append(el("span"), b);
  } else if (c.type === "select") {
    const s = el("select");
    for (const o of c.options) { const [v, t] = Array.isArray(o) ? o : [o, o]; s.append(el("option", { value: v }, t)); }
    s.value = val(c.key);
    s.onchange = () => setVal(c.key, s.value);
    ctlShow[c.key] = v => { s.value = v; };
    row.append(s);
  } else if (c.type === "color") {
    const i = el("input", { type: "color" });
    i.value = val(c.key);
    i.oninput = () => setVal(c.key, i.value);
    ctlShow[c.key] = v => { i.value = v; };
    row.append(el("span"), i);
  } else if (c.type === "text" || c.type === "textarea") {
    const i = c.type === "text" ? el("input", { type: "text" }) : el("textarea", { rows: 3, placeholder: "automatic" });
    i.value = val(c.key) || "";
    i.oninput = () => setVal(c.key, i.value);
    ctlShow[c.key] = v => { i.value = v || ""; };
    row.append(i);
  }
  if (c.help) row.append(el("div", { class: "help" }, c.help));
  if (c.key === "exaggeration") row.append(el("div", { class: "help", id: "ex-eff" }));
  return row;
}

function makePalette(c) {
  const wrap = el("div", { "data-key": c.key });
  const row = el("div", { class: "ctl", "data-key": "palette" }, el("label", {}, "Palette"));
  const sel = el("select");
  for (const name of Object.keys(PALETTES)) sel.append(el("option", { value: name }, name));
  sel.append(el("option", { value: "custom" }, "custom (edited below)"));
  row.append(sel);
  const bar = el("div", { class: "bar" });
  const stopsBox = el("div");
  const addBtn = el("button", { title: "Add a colour stop in the widest gap" }, "Add stop");
  const pal = el("div", { class: "palette" }, bar, el("details", {}, el("summary", {}, "Edit colour stops"), stopsBox, addBtn));
  const stops = () => state.settings.palette_stops || PALETTES[val("palette")] || PALETTES.reference;
  const paint = st => { bar.style.background = `linear-gradient(to right, ${st.map(([f, col]) => `${col} ${(f * 100).toFixed(1)}%`).join(", ")})`; };
  const commit = st => { state.settings.palette_stops = st.map(x => [+(+x[0]).toFixed(3), x[1]]).sort((a, b) => a[0] - b[0]); settingsChanged(); draw(); };
  function draw() {
    const st = stops();
    sel.value = state.settings.palette_stops ? "custom" : val("palette");
    paint(st);
    stopsBox.innerHTML = "";
    st.forEach(([f, col], i) => {
      const r = el("input", { type: "range", min: 0, max: 1, step: 0.005 });
      r.value = f;
      const v = el("span", { class: "val" }, (+f).toFixed(2));
      const ci = el("input", { type: "color" });
      ci.value = col;
      const x = el("button", { title: "Remove this stop" }, "×");
      const cur = () => stops().map(s => [...s]);
      r.oninput = () => { const st2 = cur(); st2[i][0] = +r.value; v.textContent = (+r.value).toFixed(2); paint([...st2].sort((a, b) => a[0] - b[0])); };
      r.onchange = () => { const st2 = cur(); st2[i][0] = +r.value; commit(st2); };
      ci.onchange = () => { const st2 = cur(); st2[i][1] = ci.value; commit(st2); };
      x.onclick = () => { const st2 = cur(); if (st2.length > 2) { st2.splice(i, 1); commit(st2); } };
      stopsBox.append(el("div", { class: "stop" }, r, v, ci, x));
    });
  }
  sel.onchange = () => {
    if (sel.value === "custom") state.settings.palette_stops = stops().map(x => [...x]);
    else { delete state.settings.palette_stops; if (sel.value === DEFAULTS.palette) delete state.settings.palette; else state.settings.palette = sel.value; }
    draw(); settingsChanged();
  };
  addBtn.onclick = () => {
    const st = stops().map(x => [...x]);
    let gi = 0, gap = -1;
    for (let i = 0; i < st.length - 1; i++) if (st[i + 1][0] - st[i][0] > gap) { gap = st[i + 1][0] - st[i][0]; gi = i; }
    st.splice(gi + 1, 0, [(st[gi][0] + st[gi + 1][0]) / 2, st[gi][1]]);
    commit(st);
  };
  ctlShow.palette = () => draw();
  draw();
  wrap.append(row, pal);
  return wrap;
}

function syncControls() {
  for (const [k, show] of Object.entries(ctlShow)) show(val(k));
  for (const k of Object.keys(DEFAULTS)) markChanged(k);
}

// ----------------------------------------------------------------------------- style preview: a fixed sample area

let sampleSeq = Date.now(), sampleTimer = null, statusTimer = null;   // monotonic across page reloads
// The style preview is drawn on the GPU (gpu.js) when the browser can: the server sends the sample's elevation and
// shape layers, and settings in GPU.LIVE redraw at once. Otherwise the server draws it (/api/sample).
let gpu = null, gpuKey = null, gpuFrame = 0;
const allSettings = () => Object.assign({}, DEFAULTS, state.settings);

function initGpu() {
  try { gpu = new GPU.Renderer($("#sample-canvas")); } catch (e) { console.warn("GPU style preview off:", e); gpu = null; }
  $("#sample-canvas").hidden = !gpu;
  $("#sample").hidden = !!gpu;
}

function sampleSize() {
  const wrap = $("#sample-wrap");
  return [Math.max(200, Math.min(720, wrap.clientWidth)), Math.max(150, Math.min(460, wrap.clientHeight))];
}

function scheduleSample(delay = 250) {
  clearTimeout(sampleTimer);
  if (!gpu) { sampleTimer = setTimeout(serverSample, delay); return; }
  drawSoon();
  const [w, h] = sampleSize(), s = allSettings();
  if (GPU.serverKey(state.sample, s, w, h) !== gpuKey || (gpu.data && gpu.derive(s).needPad))
    sampleTimer = setTimeout(gpuFetch, gpu.data ? 150 : 0);
}
const refreshSample = () => { gpuKey = null; scheduleSample(0); };

function note(sel, msg, kind = "info") {
  const b = $(sel);
  b.className = "busy " + kind;
  b.style.display = msg ? "block" : "none";
  b.textContent = msg || "";
}

function watchStatus(my, prefix) {      // show the server's progress while a sample request runs
  clearInterval(statusTimer);
  statusTimer = setInterval(async () => {
    const s = await fetch("/api/status").then(r => r.json()).catch(() => null);
    const b = $("#sample-busy");
    if (s && s.msg && my === sampleSeq && b.classList.contains("info") && b.style.display !== "none") b.textContent = `${prefix} — ${s.msg}`;
  }, 700);
}

function drawSoon() { if (!gpuFrame) gpuFrame = requestAnimationFrame(() => { gpuFrame = 0; gpuDraw(); }); }

function gpuDraw() {
  if (!gpu || !gpu.data) return;
  try {
    const r = gpu.render(allSettings());
    if (r) $("#sample-meta").textContent = `drawn in ${Math.round(r.ms)} ms`;
  } catch (e) {
    console.error(e);
    note("#sample-busy", "GPU drawing failed: " + e.message, "err");
  }
  showEx();
}

async function gpuFetch() {
  const my = ++sampleSeq;
  const [w, h] = sampleSize(), s = allSettings();
  const key = GPU.serverKey(state.sample, s, w, h);
  const msg = gpu.data && gpu.data.info.sample === SCHEMA.samples[state.sample] ? "Updating shapes" : "Loading the sample";
  note("#sample-busy", msg + "…");
  watchStatus(my, msg);
  let res;
  try {
    res = await GPU.fetchSample({ sample: state.sample, settings: state.settings, w, h, seq: my,
      have_dem: gpu.demKey || null, min_pad: gpu.data ? gpu.derive(s).pw : 0 });
  } catch (e) {
    if (my === sampleSeq) { clearInterval(statusTimer); note("#sample-busy", e.message === "Failed to fetch" ? "The server is not running (start it with start.ps1)." : e.message, "err"); }
    return;
  }
  if (my !== sampleSeq || res.stale) return;
  clearInterval(statusTimer);
  gpu.setData(res.header, res.arrays);
  gpuKey = key;
  sampleInfo = res.header.info;
  $("#sample-canvas").title = sampleInfo.sample;
  note("#sample-busy", "");
  gpuDraw();
  scheduleSample();      // the settings may have moved on while this loaded
}

async function serverSample() {
  const my = ++sampleSeq;
  const [w, h] = sampleSize();
  note("#sample-busy", "Drawing the sample…");
  watchStatus(my, "Drawing the sample");
  const r = await post("/api/sample", { sample: state.sample, settings: state.settings, w, h, seq: my }).catch(() => null);
  if (my !== sampleSeq || (r && r.status === 409)) return;
  clearInterval(statusTimer);
  if (!r || !r.ok) {
    const e = r ? await r.json().catch(() => ({ error: r.statusText })) : { error: "The server is not running (start it with start.ps1)." };
    note("#sample-busy", e.error || "Error", "err");
    return;
  }
  sampleInfo = JSON.parse(r.headers.get("X-Info"));
  const img = $("#sample");
  if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
  img.src = URL.createObjectURL(await r.blob());
  img.title = sampleInfo.sample;
  $("#sample-meta").textContent = `${sampleInfo.seconds} s`;
  note("#sample-busy", "");
  showEx();
}

// ----------------------------------------------------------------------------- your territory: processed on request

const selKey = () => JSON.stringify([selPayload(), state.settings]);
let terrTimer = null, terrRun = null, shownDone = null, detailSeq = Date.now(), view = "whole";

async function processTerritory() {
  if (!hasSel()) return;
  const r = await post("/api/territory", { selection: selPayload(), settings: state.settings }).catch(() => null);
  if (!r || !r.ok) { note("#terr-busy", "Could not reach the server.", "err"); return; }
  const d = await r.json();
  state.terr = { id: d.id, boot: d.boot, key: selKey() };
  save();
  backToWhole();
  terrRun = { state: "running", msg: "starting", elapsed: 0 };
  updateTerr();
  pollTerritory();
}

async function pollTerritory() {
  clearTimeout(terrTimer);
  const d = await fetch("/api/territory").then(r => r.json()).catch(() => null);
  if (!d) { terrTimer = setTimeout(pollTerritory, 3000); return; }
  const t = state.terr;
  const mine = t && t.boot === d.boot && d.run.id === t.id;
  terrRun = mine ? d.run : null;
  if (t && d.done && t.boot === d.boot && d.done.id === t.id) state.terrDone = Object.assign({}, t);
  const td = state.terrDone;
  const done = d.done && td && td.boot === d.boot && d.done.id === td.id ? d.done : null;
  if (done && (!shownDone || shownDone.id !== done.id)) {
    const img = $("#ov");
    img.src = `/api/territory/image?id=${done.id}&b=${d.boot}`;
    terrInfo = done.info;
    showInfo(terrInfo);
  }
  if (!done) { $("#ov").removeAttribute("src"); terrInfo = null; $("#page-info").textContent = ""; }
  shownDone = done;
  save();
  updateTerr();
  if (terrRun && terrRun.state === "running") terrTimer = setTimeout(pollTerritory, 600);
}

function updateTerr() {
  const running = terrRun && terrRun.state === "running";
  const outdated = shownDone && state.terrDone && state.terrDone.key !== selKey();
  $("#btn-stop").hidden = !running;
  $("#btn-process").classList.toggle("primary", hasSel() && (!shownDone || outdated));
  $("#terr-wrap").classList.toggle("dim", !!running);
  $("#terr-meta").textContent = view === "detail" ? "· a piece at full size" :
    shownDone ? `· ${shownDone.info.W.toLocaleString()} × ${shownDone.info.H.toLocaleString()} px · drawn in ${shownDone.seconds} s · click it to see a spot at full size` : "";
  if (running) note("#terr-busy", `Processing your territory — ${terrRun.msg}${terrRun.elapsed ? ` · ${Math.round(terrRun.elapsed)} s` : ""}`);
  else if (terrRun && terrRun.state === "error") note("#terr-busy", terrRun.msg, "err");
  else if (!hasSel()) note("#terr-busy", "Choose a preset on the left (click its name) or draw a shape on the map, then press Process territory.");
  else if (terrRun && terrRun.state === "stopped" && !shownDone) note("#terr-busy", "Stopped. Press Process territory to start again.");
  else if (!shownDone) note("#terr-busy", "Set the look with the style preview on the left, then press Process territory to draw the whole poster of your selection.");
  else if (outdated && view === "whole") note("#terr-busy", "The selection or settings changed since this was drawn. Press Process territory to update it.", "warn");
  else note("#terr-busy", "");
  showEx();
}

async function showDetail(cx, cy) {
  if (!shownDone) return;
  const my = ++detailSeq;
  const wrap = $("#terr-wrap");
  const w = Math.max(200, Math.min(1800, wrap.clientWidth)), h = Math.max(150, Math.min(1200, wrap.clientHeight));
  view = "detail";
  $("#btn-back").hidden = false;
  updateTerr();
  note("#terr-busy", "Drawing this spot at full size…");
  const r = await post("/api/detail", { selection: selPayload(), settings: state.settings, cx, cy, w, h, seq: my }).catch(() => null);
  if (my !== detailSeq || view !== "detail" || (r && r.status === 409)) return;
  if (!r || !r.ok) { const e = r ? await r.json().catch(() => ({ error: r.statusText })) : { error: "Could not reach the server." }; note("#terr-busy", e.error || "Error", "err"); return; }
  const info = JSON.parse(r.headers.get("X-Info"));
  const img = $("#detail");
  if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
  img.src = URL.createObjectURL(await r.blob());
  img.hidden = false;
  $("#ov").hidden = true;
  drawCropOnMap(info);
  note("#terr-busy", "");
  $("#terr-meta").textContent = `· a piece at full size · ${info.seconds} s`;
}

function backToWhole() {
  view = "whole";
  ++detailSeq;
  $("#detail").hidden = true;
  $("#ov").hidden = false;
  $("#btn-back").hidden = true;
  cropLayer.clearLayers();
  updateTerr();
}

function showInfo(i) {
  const cm = v => (v / 300 * 2.54).toFixed(0);
  $("#page-info").textContent = `${i.W.toLocaleString()} × ${i.H.toLocaleString()} px (${cm(i.W)} × ${cm(i.H)} cm at 300 dpi) · ` +
    `elevation data ${i.dem_full} m ${i.dem_source || ""} · ${Math.round(i.ps)} m per pixel`;
}

function showEx() {
  const ex = $("#ex-eff");
  if (!ex) return;
  const auto = val("auto_exaggeration"), base = val("exaggeration");
  const part = (label, i) => {
    const b = auto ? i.boost : 1;
    return `${label} ×${(base * b).toFixed(2)}` + (b > 1.01 ? ` (flat-terrain boost ×${b}, relief ${i.relief.toLocaleString()} m)` : ` (relief ${i.relief.toLocaleString()} m)`);
  };
  const parts = [];
  if (sampleInfo) parts.push(part("Effective: style preview", sampleInfo));
  if (terrInfo) parts.push(part(sampleInfo ? "your territory" : "Effective: your territory", terrInfo));
  ex.textContent = parts.join("; ");
}

// ----------------------------------------------------------------------------- header: presets, save, load, generate

function buildHeader() {
  const ps = $("#style-preset");
  ps.append(el("option", { value: "" }, "choose a starting look…"));
  for (const k of Object.keys(PRESETS)) ps.append(el("option", { value: k }, k));
  ps.onchange = () => {
    if (!ps.value) return;
    const styleKeys = new Set(Object.values(PRESETS).flatMap(p => Object.keys(p)).concat(["palette", "palette_stops"]));
    for (const k of styleKeys) delete state.settings[k];
    for (const [k, v] of Object.entries(PRESETS[ps.value])) if (JSON.stringify(v) !== JSON.stringify(DEFAULTS[k])) state.settings[k] = v;
    syncControls(); settingsChanged();
  };
  $("#btn-reset").onclick = () => { state.settings = {}; ps.value = ""; syncControls(); settingsChanged(); };
  $("#btn-save").onclick = () => {
    const blob = new Blob([JSON.stringify({ selection: state.sel, settings: state.settings, known: state.known }, null, 1)], { type: "application/json" });
    const a = el("a", { href: URL.createObjectURL(blob), download: "relief-poster.json" });
    document.body.append(a); a.click(); a.remove();
  };
  $("#file-load").onchange = async e => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const o = JSON.parse(await f.text());
      for (const l of drawnLayers.values()) map.removeLayer(l);
      drawnLayers.clear();
      state.sel = o.selection || { items: [], drawn: [] };
      state.sel.items = state.sel.items || [];
      state.sel.drawn = (state.sel.drawn || []).map((d, i) => Object.assign({ id: "d" + Date.now() + i, name: `Drawn shape ${i + 1}` }, d));
      state.settings = o.settings || {};
      Object.assign(state.known, o.known || {});
      for (const [id, it] of Object.entries(state.known)) entryById.set(id, it);
      for (const d of state.sel.drawn) attachDrawn(L.GeoJSON.geometryToLayer({ type: "Feature", geometry: d.geometry }).addTo(map), d);
      syncControls();
      selChanged(true);
    } catch (err) { alert("Could not read that file: " + err); }
    e.target.value = "";
  };
  $("#search").addEventListener("input", onSearch);
  $("#btn-clear").onclick = () => {
    for (const l of drawnLayers.values()) map.removeLayer(l);
    drawnLayers.clear();
    state.sel = { items: [], drawn: [] };
    selChanged(false);
  };
  $("#btn-fit").onclick = fitSelection;
  $("#ov").addEventListener("click", e => {
    const img = e.target;
    showDetail(clamp01(e.offsetX / img.clientWidth), clamp01(e.offsetY / img.clientHeight));
  });
  $("#btn-process").onclick = processTerritory;
  $("#btn-stop").onclick = async () => { await post("/api/territory/stop", {}); pollTerritory(); };
  $("#btn-back").onclick = backToWhole;
  const sp = $("#sample-pick");
  for (const [k, name] of Object.entries(SCHEMA.samples)) sp.append(el("option", { value: k }, name));
  if (!(state.sample in SCHEMA.samples)) state.sample = "coast";
  sp.value = state.sample;
  sp.onchange = () => { state.sample = sp.value; save(); refreshSample(); };
  $("#btn-generate").onclick = async () => {
    if (!hasSel()) return;
    const r = await post("/api/render", { selection: selPayload(), settings: state.settings });
    if (r.ok) { jobsActive = true; pollJobs(); }
  };
}

let jobsActive = false, jobTimer = null;
async function pollJobs() {
  clearTimeout(jobTimer);
  const d = await fetch("/api/jobs").then(r => r.json()).catch(() => null);
  const box = $("#job-info");
  box.innerHTML = "";
  let active = false;
  if (d && d.jobs.length) {
    const queued = d.jobs.filter(j => j.state === "queued").length;
    const j = d.jobs.find(j => j.state === "running") || d.jobs[0];
    if (j.state === "running" || j.state === "queued") {
      active = true;
      box.append(`Rendering${j.title ? " " + j.title : ""}: `, el("span", { class: "job-bar" }, el("i", { style: `width:${Math.round(j.progress * 100)}%` })),
        ` ${j.msg}` + (j.elapsed ? ` · ${j.elapsed} s` : "") + (queued ? ` · ${queued} queued` : ""));
    } else if (j.state === "done") {
      box.append("Done: ", el("a", { href: "/output/" + j.file, target: "_blank" }, j.file), ` (${j.size ? j.size.join(" × ") + " px, " : ""}${j.elapsed} s)`);
    } else if (j.state === "error") {
      box.append(el("span", { style: "color:#a11" }, "Render failed: " + j.msg));
    }
  }
  jobsActive = active;
  jobTimer = setTimeout(pollJobs, active ? 1000 : 6000);
}

init();
