"use strict";
// GPU style preview: draws the style sample in the browser with WebGL2, so that terrain, colour and most water and
// border settings redraw while a slider moves. Each pass mirrors a step of the server's renderer
// (src/euro/poster.py and src/relief.py); keep them in step:
//   blur      terrain(): ndimage.gaussian_filter of the elevation (scipy weights, "reflect" edges)
//   sky       relief.sky_view (valley darkening), with numba's per-pixel jitter reproduced in 64-bit integers
//   sun       poster.light(): slope lighting and relief.sun_visibility (soft cast shadows)
//   colour    poster.colour(): hypsometric ramp, saturation, light tints, contrast, brightness, highlight shoulder
//   lanczos   poster._resize(): PIL's Lanczos resize from the supersampled grid to page pixels (PIL's own weights)
//   compose   poster.compose(), then sRGB, then the cities and text (drawn by the server, sent as an RGBA matte)
// The server sends the elevation and the shape layers once (/api/gpu/sample); only settings that change shapes or
// the grid need it again (GPU.serverKey).

const GPU = (() => {
  // settings drawn here without asking the server (everything else changes the shape layers or the grid)
  const LIVE = new Set(["exaggeration", "auto_exaggeration", "smooth", "sun_az", "sun_alt", "shadows", "sun_soft", "sun",
    "sky", "sky_radius_km", "gamma", "palette", "palette_mode", "palette_top_m", "palette_stops", "saturation",
    "brightness", "sun_tint", "sky_tint", "sea_color", "coast_rim", "lake_color", "river_color", "border_color",
    "border_opacity", "outline_color", "neighbours", "neighbours_opacity", "neighbours_saturation", "background",
    "slab_color", "drop_shadow"]);
  const PAD_MAX = 1024;   // the largest elevation padding the server sends (GPU_PAD in poster.py)

  const HEAD = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
`;
  const VS = `#version 300 es
void main() { vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2)); gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }`;

  const FS_BLUR = HEAD + `
uniform sampler2D src; uniform ivec2 dir; uniform int radius; uniform float wts[65];
out float o;
int refl(int i, int n) { return i < 0 ? -i - 1 : (i >= n ? 2 * n - i - 1 : i); }
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy), n = textureSize(src, 0);
  float acc = 0.0;
  for (int k = -radius; k <= radius; k++) {
    ivec2 q = p + dir * k;
    acc += texelFetch(src, ivec2(refl(q.x, n.x), refl(q.y, n.y)), 0).r * wts[k + radius];
  }
  o = acc;
}`;

  // shared by the sky and sun passes: elevation x exaggeration in the server's padded grid (gp) coordinates
  const ELEV = `
uniform sampler2D dem;          // (smoothed) elevation on the padded grid the server sent (gb)
uniform int off;                // gb texel = gp coordinate + off
uniform int pw;                 // gp coordinate = gw pixel + pw
uniform ivec2 lo; uniform ivec2 hi;   // gp coordinates rays may visit (the server's grid, within the texture)
uniform float ps; uniform float ex; uniform float hmax;
float hz(int x, int y) { return texelFetch(dem, ivec2(x + off, y + off), 0).r * ex; }
bool outside(float x, float y) { return x < float(lo.x) || y < float(lo.y) || x > float(hi.x) || y > float(hi.y); }
`;

  const FS_SKY = HEAD + ELEV + `
uniform float radius;
out float o;
uvec2 mul64(uint a, uint b) {        // full 64-bit product as (high, low) words
  uint a0 = a & 0xFFFFu, a1 = a >> 16, b0 = b & 0xFFFFu, b1 = b >> 16;
  uint p00 = a0 * b0, p01 = a0 * b1, p10 = a1 * b0, p11 = a1 * b1;
  uint mid = (p00 >> 16) + (p01 & 0xFFFFu) + (p10 & 0xFFFFu);
  return uvec2(p11 + (p01 >> 16) + (p10 >> 16) + (mid >> 16), (p00 & 0xFFFFu) | (mid << 16));
}
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  int c = p.x + pw, r = p.y + pw;
  float h0 = hz(c, r);
  // numba: ((r * 73856093) ^ (c * 19349663)) % 1000 / 1000 in int64; 2^32 mod 1000 = 296
  uvec2 a = mul64(uint(r), 73856093u), b = mul64(uint(c), 19349663u);
  uint hw = a.x ^ b.x, lw = a.y ^ b.y;
  float jit = float(((hw % 1000u) * 296u + lw % 1000u) % 1000u) / 1000.0;
  float acc = 0.0;
  for (int k = 0; k < 16; k++) {
    float an = 6.283185307179586 * (float(k) + jit) / 16.0;
    float dx = cos(an), dy = sin(an);
    float best = 0.0, d = 1.0;
    for (int i = 0; i < 400; i++) {
      if (d > radius) break;
      float x = float(c) + dx * d, y = float(r) + dy * d;
      if (outside(x, y)) break;
      float t = (hz(int(x + 0.5), int(y + 0.5)) - h0) / (d * ps);
      if (t > best) best = t;
      if ((hmax - h0) / (d * ps) <= best) break;
      d = d * 1.22 + 0.5;
    }
    acc += 1.0 - best / sqrt(1.0 + best * best);
  }
  o = acc / 16.0;
}`;

  const FS_SUN = HEAD + ELEV + `
uniform sampler2D sky;
uniform float az; uniform float alt; uniform float soft; uniform bool shadows;
out vec4 o;
float bilin(float y, float x) {
  int x0 = min(int(x), hi.x - 1), y0 = min(int(y), hi.y - 1);
  float fx = x - float(x0), fy = y - float(y0);
  return (hz(x0, y0) * (1.0 - fx) + hz(x0 + 1, y0) * fx) * (1.0 - fy) + (hz(x0, y0 + 1) * (1.0 - fx) + hz(x0 + 1, y0 + 1) * fx) * fy;
}
float sunVis(int c, int r, float h0) {
  float dx = sin(az), dy = -cos(az);
  float tlo = tan(max(alt - soft, 0.002)), thi = tan(alt + soft);
  float best = -1e9, d = 1.0;
  for (int i = 0; i < 4000; i++) {
    float x = float(c) + dx * d, y = float(r) + dy * d;
    if (outside(x, y)) break;
    float t = (bilin(y, x) - h0) / (d * ps);
    if (t > best) { best = t; if (best >= thi) break; }
    if ((hmax - h0) / (d * ps) < tlo) break;
    d += d < 24.0 ? 1.0 : d * 0.04;
  }
  float v = clamp((alt + soft - atan(best)) / (2.0 * soft), 0.0, 1.0);
  return v * v * (3.0 - 2.0 * v);
}
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  int c = p.x + pw, r = p.y + pw;
  float h0 = hz(c, r);
  float gx = (hz(c + 1, r) - hz(c - 1, r)) / (2.0 * ps);
  float gy = (hz(c, r + 1) - hz(c, r - 1)) / (2.0 * ps);
  float inv = 1.0 / sqrt(gx * gx + gy * gy + 1.0);
  float lx = sin(az) * cos(alt), ly = cos(az) * cos(alt), lz = sin(alt);
  float lam = max((-gx * lx + gy * ly + lz) * inv, 0.0);
  float vis = shadows ? sunVis(c, r, h0) : 1.0;
  // elevation for the colour ramp, lit fraction of the sun, sky light before the sky-strength factor
  o = vec4(texelFetch(dem, ivec2(c + off, r + off), 0).r, lam * vis, texelFetch(sky, p, 0).r * (0.5 + 0.5 * inv), 1.0);
}`;

  const FS_COLOUR = HEAD + `
uniform sampler2D lit;
uniform int nStops; uniform float sv[32]; uniform vec3 sc[32];
uniform float sunF; uniform float skyF; uniform float sat; uniform float gam; uniform float bright;
uniform vec3 sunTint; uniform vec3 skyTint;
out vec4 o;
vec3 toLin(vec3 c) { return vec3(c.r <= 0.04045 ? c.r / 12.92 : pow((c.r + 0.055) / 1.055, 2.4),
                                 c.g <= 0.04045 ? c.g / 12.92 : pow((c.g + 0.055) / 1.055, 2.4),
                                 c.b <= 0.04045 ? c.b / 12.92 : pow((c.b + 0.055) / 1.055, 2.4)); }
float shoulder(float v) { return v > 0.8 ? 0.8 + 0.2 * tanh((v - 0.8) / 0.2) : v; }
void main() {
  vec4 L = texelFetch(lit, ivec2(gl_FragCoord.xy), 0);
  float h = L.r;
  vec3 c = sc[0];
  if (h >= sv[nStops - 1]) c = sc[nStops - 1];
  else if (h > sv[0]) {
    for (int j = 0; j < 31; j++) {
      if (j + 1 >= nStops) break;
      if (h < sv[j + 1]) { c = sc[j] + (sc[j + 1] - sc[j]) / (sv[j + 1] - sv[j]) * (h - sv[j]); break; }
    }
  }
  vec3 alb = toLin(c);
  if (sat != 1.0) { float lum = dot(alb, vec3(0.2126, 0.7152, 0.0722)); alb = max(lum + (alb - lum) * sat, 0.0); }
  vec3 lt = (sunF * L.g) * sunTint + (skyF * L.b) * skyTint;
  if (gam != 1.0) lt = pow(lt, vec3(gam));
  vec3 rgb = alb * lt * bright;
  o = vec4(shoulder(rgb.r), shoulder(rgb.g), shoulder(rgb.b), 1.0);
}`;

  const FS_LANCZOS = HEAD + `
uniform sampler2D src; uniform sampler2D coef; uniform int ksize; uniform bool horiz;
out vec4 o;
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  int i = horiz ? p.x : p.y;
  int x0 = int(texelFetch(coef, ivec2(i, 0), 0).r);
  vec4 acc = vec4(0.0);
  for (int k = 0; k < 64; k++) {
    if (k >= ksize) break;
    float w = texelFetch(coef, ivec2(i, k + 1), 0).r;
    if (w == 0.0) continue;
    acc += texelFetch(src, horiz ? ivec2(x0 + k, p.y) : ivec2(p.x, x0 + k), 0) * w;
  }
  o = acc;
}`;

  const FS_COMPOSE = HEAD + `
uniform sampler2D rgbT; uniform sampler2D m0; uniform sampler2D m1; uniform sampler2D m2; uniform sampler2D overlay;
uniform ivec4 frame; uniform int P; uniform int H;
uniform vec3 bg; uniform vec3 bgS; uniform vec3 seaC; uniform vec3 slabC; uniform vec3 riverC; uniform vec3 lakeC;
uniform vec3 borderC; uniform vec3 outlineC;
uniform float dropShadow; uniform float coastRim; uniform float borderOp; uniform float nOp; uniform float nSat;
uniform bool neighbours; uniform bool hasRim; uniform bool hasSlab; uniform bool hasRivers; uniform bool hasLakes;
uniform bool hasBorder; uniform bool hasOutline;
out vec4 o;
vec3 over(vec3 b, vec3 c, float a) { return b * (1.0 - a) + c * a; }
float srgb(float v) { v = clamp(v, 0.0, 1.0); return v <= 0.0031308 ? v * 12.92 : 1.055 * pow(v, 1.0 / 2.4) - 0.055; }
void main() {
  ivec2 q = ivec2(int(gl_FragCoord.x), H - 1 - int(gl_FragCoord.y));
  vec3 s8 = bgS;
  if (q.x >= frame.x && q.y >= frame.y && q.x < frame.x + frame.z && q.y < frame.y + frame.w) {
    ivec2 i = q - frame.xy;
    vec4 a = texelFetch(m0, i, 0), b = texelFetch(m1, i, 0), c = texelFetch(m2, i, 0);
    float sel = a.r, neigh = a.g;
    vec3 rgb = texelFetch(rgbT, i + P, 0).rgb;
    vec3 img = bg;
    if (dropShadow > 0.0) img *= 1.0 - dropShadow * b.r;
    img = over(img, seaC, a.b);
    if (coastRim > 0.0 && hasRim) img = over(img, seaC * seaC * seaC, coastRim * 0.5 * a.a);
    if (hasSlab) img = img * b.g + slabC * (b.b * 1.25);
    vec3 land = rgb, nsrc = rgb;
    if (hasRivers) { land = over(land, riverC, b.a); nsrc = over(nsrc, riverC, b.a * 0.45); }
    if (hasLakes) { land = over(land, lakeC, c.r); nsrc = over(nsrc, lakeC, c.r); }
    if (neighbours) {
      float lum = dot(nsrc, vec3(0.2126, 0.7152, 0.0722));
      vec3 ni = lum + (nsrc - lum) * nSat;
      ni = bg * (1.0 - nOp) + ni * nOp;
      img = img * (1.0 - sel - neigh) + land * sel + ni * neigh;
    } else img = img * (1.0 - sel) + land * sel;
    if (hasBorder) img = over(img, borderC, c.g * borderOp);
    if (hasOutline) img = over(img, outlineC, c.b);
    s8 = floor(vec3(srgb(img.r), srgb(img.g), srgb(img.b)) * 255.0 + 0.5);
  }
  vec4 ov = texelFetch(overlay, q, 0);
  if (ov.a > 0.0) s8 = floor(ov.rgb * 255.0 * ov.a + s8 * (1.0 - ov.a) + 0.5);
  o = vec4(s8 / 255.0, 1.0);
}`;

  // ------------------------------------------------------------------------- colour helpers (as relief.py)
  const hex2rgb = h => [0, 2, 4].map(i => parseInt(h.replace("#", "").slice(i, i + 2), 16) / 255);
  const toLin = c => c.map(v => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
  const lin = h => toLin(hex2rgb(h));
  const interp = (x, xp, fp) => {
    if (x <= xp[0]) return fp[0];
    if (x >= xp[xp.length - 1]) return fp[fp.length - 1];
    let j = 0;
    while (x >= xp[j + 1]) j++;
    return fp[j] + (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]) * (x - xp[j]);
  };

  function lanczosCoef(inSize, outSize) {    // PIL's precompute_coeffs with its Lanczos filter (support 3)
    const sinc = x => { if (x === 0) return 1; x *= Math.PI; return Math.sin(x) / x; };
    const lz = x => (-3 <= x && x < 3) ? sinc(x) * sinc(x / 3) : 0;
    const scale = inSize / outSize, fs = Math.max(scale, 1), support = 3 * fs;
    const ksize = Math.ceil(support) * 2 + 1;
    const data = new Float32Array(outSize * (ksize + 1));
    for (let xx = 0; xx < outSize; xx++) {
      const center = (xx + 0.5) * scale;
      let xmin = Math.trunc(center - support + 0.5); if (xmin < 0) xmin = 0;
      let xmax = Math.trunc(center + support + 0.5); if (xmax > inSize) xmax = inSize;
      xmax -= xmin;
      const k = []; let ww = 0;
      for (let x = 0; x < xmax; x++) { const w = lz((x + xmin - center + 0.5) / fs); k.push(w); ww += w; }
      data[xx] = xmin;
      for (let x = 0; x < xmax; x++) data[(x + 1) * outSize + xx] = ww !== 0 ? k[x] / ww : k[x];
    }
    return { data, ksize, w: outSize, h: ksize + 1 };
  }

  function gaussWeights(sigma) {           // scipy.ndimage._gaussian_kernel1d, truncate 4
    const r = Math.min(32, Math.trunc(4 * sigma + 0.5));
    const w = [];
    let sum = 0;
    for (let x = -r; x <= r; x++) { const v = Math.exp(-0.5 / (sigma * sigma) * x * x); w.push(v); sum += v; }
    return { r, w: w.map(v => v / sum) };
  }

  // ------------------------------------------------------------------------- the renderer
  class Renderer {
    constructor(canvas) {
      const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, depth: false, preserveDrawingBuffer: true });
      if (!gl) throw new Error("WebGL2 is not available");
      if (!gl.getExtension("EXT_color_buffer_float")) throw new Error("this GPU cannot render to float textures");
      this.gl = gl;
      this.canvas = canvas;
      this.vao = gl.createVertexArray();
      this.prog = {};
      for (const [k, fs] of Object.entries({ blur: FS_BLUR, sky: FS_SKY, sun: FS_SUN, colour: FS_COLOUR,
        lanczos: FS_LANCZOS, compose: FS_COMPOSE })) this.prog[k] = this.program(fs);
      this.tex = {};
      this.fbo = gl.createFramebuffer();
      this.keys = {};
      this.data = null;
    }

    program(fs) {
      const gl = this.gl;
      const sh = (type, src) => {
        const s = gl.createShader(type);
        gl.shaderSource(s, src);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
        return s;
      };
      const p = gl.createProgram();
      gl.attachShader(p, sh(gl.VERTEX_SHADER, VS));
      gl.attachShader(p, sh(gl.FRAGMENT_SHADER, fs));
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      const loc = {};
      const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
      for (let i = 0; i < n; i++) {
        const u = gl.getActiveUniform(p, i), name = u.name.replace(/\[0\]$/, "");
        loc[name] = gl.getUniformLocation(p, u.name);
      }
      return { p, loc };
    }

    texture(name, w, h, ifmt, fmt, type, data = null) {
      const gl = this.gl;
      let t = this.tex[name];
      if (!t || t.w !== w || t.h !== h || t.ifmt !== ifmt) {
        if (t) gl.deleteTexture(t.t);
        t = this.tex[name] = { t: gl.createTexture(), w, h, ifmt };
        gl.bindTexture(gl.TEXTURE_2D, t.t);
        for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST],
          [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
        gl.texImage2D(gl.TEXTURE_2D, 0, ifmt, w, h, 0, fmt, type, data);
      } else if (data) {
        gl.bindTexture(gl.TEXTURE_2D, t.t);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, w, h, fmt, type, data);
      }
      return t;
    }

    // one pass: program, uniforms {name: [kind, value]}, input textures {name: texture}, output texture or null (canvas)
    pass(name, uniforms, inputs, target, w, h) {
      const gl = this.gl, { p, loc } = this.prog[name];
      gl.useProgram(p);
      let unit = 0;
      for (const [k, t] of Object.entries(inputs)) {
        gl.activeTexture(gl.TEXTURE0 + unit);
        gl.bindTexture(gl.TEXTURE_2D, t.t);
        gl.uniform1i(loc[k], unit++);
      }
      for (const [k, [kind, v]] of Object.entries(uniforms)) {
        if (loc[k] === undefined) continue;
        gl["uniform" + kind](loc[k], ...(kind.endsWith("v") ? [v] : (Array.isArray(v) ? v : [v])));
      }
      if (target) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.fbo);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, target.t, 0);
      } else gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, w, h);
      gl.bindVertexArray(this.vao);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    // header and arrays from /api/gpu/sample; the elevation is kept when the server did not resend it
    setData(header, arrays) {
      const gl = this.gl;
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      const [ww, wh] = [header.frame[2], header.frame[3]];
      for (let i = 0; i < 3; i++)
        this.texture("m" + i, ww, wh, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, arrays.masks.subarray(i * ww * wh * 4, (i + 1) * ww * wh * 4));
      this.texture("overlay", header.w, header.h, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, arrays.overlay);
      if (arrays.dem) {
        const [gw, gh] = header.gw, pb = header.pb;
        this.texture("dem", gw + 2 * pb, gh + 2 * pb, gl.R32F, gl.RED, gl.FLOAT, arrays.dem);
        this.demKey = header.dem_key;
        this.hmaxDem = header.hmax_dem;
        this.demPad = pb;
        this.keys = {};
      }
      const [gw, gh] = header.gw, [g_w, g_h] = header.g;
      if (gw !== g_w || gh !== g_h) {
        const ch = lanczosCoef(gw, g_w), cv = lanczosCoef(gh, g_h);
        this.coefH = { k: ch.ksize, t: this.texture("coefH", ch.w, ch.h, gl.R32F, gl.RED, gl.FLOAT, ch.data) };
        this.coefV = { k: cv.ksize, t: this.texture("coefV", cv.w, cv.h, gl.R32F, gl.RED, gl.FLOAT, cv.data) };
      }
      this.canvas.width = header.w;
      this.canvas.height = header.h;
      this.data = header;
      this.keys.colour = null;     // the composite always runs; the colour key resets so the resize runs too
    }

    // derived numbers the passes and the page need, as terrain_grids() and Ctx.ex/stops compute them
    derive(s) {
      const d = this.data, st = d.stats, ps = d.ps_w;
      const ex = s.exaggeration * (s.auto_exaggeration ? st.boost : 1) * Math.pow(Math.max(1, ps / st.ps_ref), 0.5);
      const altp = (Math.max(s.sun_alt - s.sun_soft, 2)) * Math.PI / 180;
      const ray = s.shadows ? st.hmax_frame * 1.1 * ex / Math.tan(altp) / ps : 0;
      const pw = Math.trunc(Math.min(1500, Math.max(ray, s.sky_radius_km * 1000 / ps))) + 4;
      return { ex, pw, needPad: pw > this.demPad && this.demPad < PAD_MAX };
    }

    stops(s) {
      const st = this.data.stats;
      let stops = (s.palette_stops || PALETTES[s.palette] || PALETTES.reference).map(([f, c]) => [+f, c]);
      stops.sort((a, b) => a[0] - b[0]);
      let vals;
      if (s.palette_mode === "quantile") {
        const xs = st.quantiles.map((_, i) => i);
        vals = stops.map(([f]) => interp(f * 100, xs, st.quantiles));
        for (let i = 1; i < vals.length; i++) vals[i] = Math.max(vals[i], vals[i - 1] + 0.01);
      } else {
        const top = s.palette_mode === "absolute" ? +s.palette_top_m : Math.max(st.hmax, 20);
        vals = stops.map(([f]) => f * top);
      }
      return stops.slice(0, 32).map(([, c], i) => [vals[i], hex2rgb(c)]);
    }

    render(s) {
      if (!this.data || !this.tex.dem) return null;
      const gl = this.gl, d = this.data, t0 = performance.now();
      const [gw, gh] = d.gw, [g_w, g_h] = d.g, pb = this.demPad;
      const ps = d.ps_w, { ex, pw } = this.derive(s);
      const sigma = s.smooth * d.stats.ps_ref / ps;
      const RGBA = [gl.RGBA32F, gl.RGBA, gl.FLOAT], R = [gl.R32F, gl.RED, gl.FLOAT];
      // gp coordinates inside the texture (if the padding needed exceeds what was sent, rays stop at its edge)
      const tw = gw + 2 * pb, th = gh + 2 * pb, off = pb - pw;
      const lo = [Math.max(0, -off), Math.max(0, -off)];
      const hi = [Math.min(gw + 2 * pw - 1, tw - 1 - off), Math.min(gh + 2 * pw - 1, th - 1 - off)];
      const elev = { off: ["1i", off], pw: ["1i", pw], lo: ["2i", lo], hi: ["2i", hi], ps: ["1f", ps], ex: ["1f", ex],
        hmax: ["1f", this.hmaxDem * ex] };

      const kBlur = JSON.stringify([this.demKey, sigma > 0.05 ? sigma : 0]);
      if (this.keys.blur !== kBlur) {
        if (sigma > 0.05) {
          const { r, w } = gaussWeights(sigma);
          const wts = new Float32Array(65); wts.set(w);
          const tmp = this.texture("blurTmp", tw, th, ...R), out = this.texture("demS", tw, th, ...R);
          // scipy filters axis 0 (rows) first, then axis 1
          this.pass("blur", { dir: ["2i", [0, 1]], radius: ["1i", r], wts: ["1fv", wts] }, { src: this.tex.dem }, tmp, tw, th);
          this.pass("blur", { dir: ["2i", [1, 0]], radius: ["1i", r], wts: ["1fv", wts] }, { src: tmp }, out, tw, th);
          this.demUse = out;
        } else this.demUse = this.tex.dem;
        this.keys.blur = kBlur;
      }
      const az = s.sun_az * Math.PI / 180, alt = s.sun_alt * Math.PI / 180, soft = s.sun_soft * Math.PI / 180;
      const kSky = JSON.stringify([kBlur, ex, s.sky_radius_km, pw]);
      if (this.keys.sky !== kSky) {
        this.pass("sky", { ...elev, radius: ["1f", s.sky_radius_km * 1000 / ps] }, { dem: this.demUse },
          this.texture("sky", gw, gh, ...R), gw, gh);
        this.keys.sky = kSky;
      }
      const kSun = JSON.stringify([kSky, az, alt, soft, !!s.shadows]);
      if (this.keys.sun !== kSun) {
        this.pass("sun", { ...elev, az: ["1f", az], alt: ["1f", alt], soft: ["1f", soft], shadows: ["1i", s.shadows ? 1 : 0] },
          { dem: this.demUse, sky: this.tex.sky }, this.texture("lit", gw, gh, ...RGBA), gw, gh);
        this.keys.sun = kSun;
      }
      const stops = this.stops(s);
      const flat = Math.max(s.sun * Math.sin(alt) + s.sky, 1e-3);
      const kCol = JSON.stringify([kSun, stops, s.sun, s.sky, s.saturation, s.gamma, s.brightness, s.sun_tint, s.sky_tint]);
      if (this.keys.colour !== kCol) {
        const sv = new Float32Array(32), sc = new Float32Array(96);
        stops.forEach(([v, c], i) => { sv[i] = v; sc.set(c, i * 3); });
        this.pass("colour", { nStops: ["1i", stops.length], sv: ["1fv", sv], sc: ["3fv", sc], sunF: ["1f", s.sun / flat],
          skyF: ["1f", s.sky / flat], sat: ["1f", s.saturation], gam: ["1f", s.gamma], bright: ["1f", s.brightness],
          sunTint: ["3f", lin(s.sun_tint)], skyTint: ["3f", lin(s.sky_tint)] }, { lit: this.tex.lit },
          this.texture("col", gw, gh, ...RGBA), gw, gh);
        if (gw !== g_w || gh !== g_h) {
          const mid = this.texture("lzH", g_w, gh, ...RGBA);
          this.pass("lanczos", { ksize: ["1i", this.coefH.k], horiz: ["1i", 1] }, { src: this.tex.col, coef: this.coefH.t }, mid, g_w, gh);
          this.pass("lanczos", { ksize: ["1i", this.coefV.k], horiz: ["1i", 0] }, { src: mid, coef: this.coefV.t },
            this.texture("rgbG", g_w, g_h, ...RGBA), g_w, g_h);
          this.rgbG = this.tex.rgbG;
        } else this.rgbG = this.tex.col;
        this.keys.colour = kCol;
      }
      const has = d.has;
      this.pass("compose", {
        frame: ["4i", d.frame], P: ["1i", d.P], H: ["1i", d.h], bg: ["3f", lin(s.background)],
        bgS: ["3f", hex2rgb(s.background).map(v => Math.round(v * 255))], seaC: ["3f", lin(s.sea_color)],
        slabC: ["3f", lin(s.slab_color)], riverC: ["3f", lin(s.river_color)], lakeC: ["3f", lin(s.lake_color)],
        borderC: ["3f", lin(s.border_color)], outlineC: ["3f", lin(s.outline_color)],
        dropShadow: ["1f", +s.drop_shadow], coastRim: ["1f", +s.coast_rim], borderOp: ["1f", +s.border_opacity],
        nOp: ["1f", +s.neighbours_opacity], nSat: ["1f", +s.neighbours_saturation], neighbours: ["1i", s.neighbours ? 1 : 0],
        hasRim: ["1i", has.rim ? 1 : 0], hasSlab: ["1i", has.slab_t ? 1 : 0], hasRivers: ["1i", has.rivers ? 1 : 0],
        hasLakes: ["1i", has.lakes ? 1 : 0], hasBorder: ["1i", has.border ? 1 : 0], hasOutline: ["1i", has.outline ? 1 : 0],
      }, { rgbT: this.rgbG, m0: this.tex.m0, m1: this.tex.m1, m2: this.tex.m2, overlay: this.tex.overlay }, null, d.w, d.h);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, this.px1 || (this.px1 = new Uint8Array(4)));  // wait for the GPU, so the time is real
      return { ms: performance.now() - t0, ex, pw };
    }
  }

  // the part of the settings that needs the server: anything not drawn live, plus the sample and the size
  const serverKey = (sample, s, w, h) =>
    JSON.stringify([sample, w, h, Object.keys(s).filter(k => !LIVE.has(k)).sort().map(k => [k, s[k]])]);

  async function fetchSample(body) {
    const r = await fetch("/api/gpu/sample", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.status === 409) return { stale: true };
    if (!r.ok) {
      const e = await r.json().catch(() => ({ error: r.statusText }));
      throw new Error(e.error || "Error");
    }
    const buf = await r.arrayBuffer();
    const hl = new DataView(buf).getUint32(0, true);
    const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl)));
    const arrays = {}, base = 4 + hl;
    for (const sct of header.sections)
      arrays[sct.name] = sct.dtype === "float32" ? new Float32Array(buf, base + sct.offset, sct.length / 4)
        : new Uint8Array(buf, base + sct.offset, sct.length);
    return { header, arrays, bytes: buf.byteLength };
  }

  return { Renderer, serverKey, fetchSample, LIVE };
})();
