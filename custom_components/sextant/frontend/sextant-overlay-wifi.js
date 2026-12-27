// The Wi-Fi signal map over Live's plan (sextant-addons.js, liveOverlays), and its legend.
import { builtin } from "./sextant-addons.js";
import { bilinear, hslRgb, signalColour } from "./sextant-map.js";

/** The hue an access point is drawn in, from the host's colour for it. */
function apHue(css) { const m = /hsla?\((\d+(?:\.\d+)?)/.exec(css || ""); return m ? Number(m[1]) : 0; }

const WIFI_SUB = 5;          // raster pixels per field grid step: 50 cm -> 10 cm
const WIFI_SPOT_M = 0.55;    // a measured square's spot: the Gaussian's sigma

/** The Wi-Fi map rendered once per load into a canvas at 10 cm a pixel, with
 * the numbers behind each pixel for the readout. Exported for the tests. */
export function buildWifiRaster(h, dark = false) {
  const f = h.field, cells = h.cells || [];
  const estimated = h.mode === "estimated" && f && f.aps?.length;
  let x0, y0, t, W, H;
  if (estimated) {
    t = f.step / WIFI_SUB; x0 = f.x0; y0 = f.y0; W = (f.w - 1) * WIFI_SUB + 1; H = (f.h - 1) * WIFI_SUB + 1;
  } else if (cells.length) {
    const size = cells[0].size, pad = 2 * size;
    t = size / 10;
    const xs = cells.map((c) => c.x), ys = cells.map((c) => c.y);
    x0 = Math.min(...xs) - pad; y0 = Math.min(...ys) - pad;
    W = Math.ceil((Math.max(...xs) + size + pad - x0) / t) + 1; H = Math.ceil((Math.max(...ys) + size + pad - y0) / t) + 1;
  } else return null;
  const n = W * H, dbm = new Float32Array(n).fill(NaN), ap = new Int16Array(n).fill(-1), conf = new Float32Array(n);
  let aps;
  if (estimated) {
    aps = f.aps;
    const best = new Float32Array(n).fill(-Infinity);
    const bil = (arr, gx, gy) => {
      const ix = Math.min(Math.floor(gx), f.w - 2), iy = Math.min(Math.floor(gy), f.h - 2);
      const fx = gx - ix, fy = gy - iy, o = iy * f.w + ix;
      return (arr[o] * (1 - fx) + arr[o + 1] * fx) * (1 - fy) + (arr[o + f.w] * (1 - fx) + arr[o + f.w + 1] * fx) * fy;
    };
    const one = f.w < 2 || f.h < 2;
    aps.forEach((m, a) => {
      const vals = f.values[m];
      for (let j = 0, p = 0; j < H; j++) for (let i = 0; i < W; i++, p++) {
        const v = one ? vals[0] : bil(vals, i / WIFI_SUB, j / WIFI_SUB);
        if (v > best[p]) { best[p] = v; ap[p] = a; }
      }
    });
    for (let j = 0, p = 0; j < H; j++) for (let i = 0; i < W; i++, p++) {
      dbm[p] = best[p];
      conf[p] = (f.w < 2 || f.h < 2 ? f.conf[0] : bil(f.conf, i / WIFI_SUB, j / WIFI_SUB)) / 100;
    }
  } else {
    aps = [...new Set(cells.map((c) => c.ap))].sort();
    const idx = Object.fromEntries(aps.map((m, i) => [m, i]));
    const wsum = new Float32Array(n), wdbm = new Float32Array(n);
    const votes = aps.map(() => new Float32Array(n));
    const size = cells[0].size, sig = WIFI_SPOT_M * size, rad = 3 * sig;
    for (const c of cells) {
      const cx = c.x + size / 2, cy = c.y + size / 2;
      const i0 = Math.max(0, Math.floor((cx - rad - x0) / t)), i1 = Math.min(W - 1, Math.ceil((cx + rad - x0) / t));
      const j0 = Math.max(0, Math.floor((cy - rad - y0) / t)), j1 = Math.min(H - 1, Math.ceil((cy + rad - y0) / t));
      const v = votes[idx[c.ap]];
      for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) {
        const dx = x0 + i * t - cx, dy = y0 + j * t - cy;
        const w = Math.exp(-(dx * dx + dy * dy) / (2 * sig * sig));
        if (w < 0.01) continue;
        const p = j * W + i;
        wsum[p] += w; wdbm[p] += w * c.dbm; v[p] += w;
      }
    }
    for (let p = 0; p < n; p++) {
      if (wsum[p] < 0.02) continue;
      dbm[p] = wdbm[p] / wsum[p];
      conf[p] = Math.min(1, wsum[p]);
      let top = -1, tv = 0;
      votes.forEach((v, a) => { if (v[p] > tv) { tv = v[p]; top = a; } });
      ap[p] = top;
    }
  }
  const canvas = typeof OffscreenCanvas !== "undefined" ? new OffscreenCanvas(W, H) : Object.assign(document.createElement("canvas"), { width: W, height: H });
  const cx2 = canvas.getContext("2d");
  if (cx2) {
    const img = cx2.createImageData(W, H), px = img.data;
    const hues = aps.map((m) => apHue(h.colours?.[m]));
    for (let p = 0; p < n; p++) {
      if (!Number.isFinite(dbm[p])) continue;
      let rgb, alpha;
      if (h.mode === "ap") { rgb = hslRgb(hues[ap[p]] ?? 0, 0.65, 0.52); alpha = 0.6 * conf[p]; }
      else {
        const q = Math.max(0, Math.min(1, (dbm[p] + 80) / 30));
        rgb = hslRgb(q * 125, 0.72, 0.46);
        alpha = estimated ? 0.16 + 0.44 * conf[p] : 0.6 * conf[p];
      }
      px[4 * p] = rgb[0]; px[4 * p + 1] = rgb[1]; px[4 * p + 2] = rgb[2]; px[4 * p + 3] = Math.round(255 * alpha);
    }
    cx2.putImageData(img, 0, 0);
  }
  return { canvas, x0, y0, t, W, H, dbm, ap, conf, aps, estimated: !!estimated };
}

/** The access point each cell and field key is of, its own colour in a fixed order, so a colour means the same access
 * point on every floor and every visit. */
function coloursOf(r) {
  const macs = Object.keys(r.aps || {}).sort();
  for (const c of r.cells || []) if (!macs.includes(c.ap)) macs.push(c.ap);
  return Object.fromEntries(macs.map((m, i) => [m, `hsla(${Math.round((i * 360) / Math.max(macs.length, 1) + 15) % 360}, 65%, 52%, 0.55)`]));
}

/** What each band's model says, for the legend: "2.4 GHz ±6 dB, 5 GHz ±8 dB". */
function modelText(models) {
  const parts = Object.entries(models || {}).filter(([, m]) => m?.rms != null)
    .map(([b, m]) => (b === "mixed" ? `±${Math.round(m.rms)} dB (bands not told apart yet)` : `${b} GHz ±${Math.round(m.rms)} dB`));
  return parts.join(", ");
}

/** The band the map keeps to ("2.4", "5", "6"), or null for all. */
const bandOf = (options) => (["2.4", "5", "6"].includes(options.wifi_heat_band) ? options.wifi_heat_band : null);

/** The view: the estimated field unless measured or access point was picked
 * ("signal", the old name for measured, reads as it). */
const modeOf = ({ wifi_heat_mode: m }) => (m === "ap" ? "ap" : m === "measured" || m === "signal" ? "measured" : "estimated");

function create({ lit: { html, nothing }, ui, host }) {
  let floor = null, key = null, answer = null, stopped = false, asks = 0;
  let heat = null;     // what is drawn: {cells, field, mode, names: {mac: name}, colours: {mac: css}}
  let raster = null, rasterDark = false;
  let at = null;       // the readout point: {x, y, idx} under the pointer (or the last tap)

  function rasterNow(dark = rasterDark) {
    if (!heat) return null;
    if (!raster || dark !== rasterDark) { raster = buildWifiRaster(heat, dark); rasterDark = dark; }
    return raster;
  }

  function indexOf(r, p) {
    const i = Math.round((p.x - r.x0) / r.t), j = Math.round((p.y - r.y0) / r.t);
    return i < 0 || j < 0 || i >= r.W || j >= r.H ? -1 : j * r.W + i;
  }

  /** Move the readout to this point of the plan, or take it away. */
  function point(p) {
    const r = rasterNow(), idx = p && r ? indexOf(r, p) : -1;
    const now = idx >= 0 && Number.isFinite(r.dbm[idx]) ? { x: p.x, y: p.y, idx } : null;
    if ((now?.idx ?? -1) !== (at?.idx ?? -1)) { at = now; host.redraw(); }
  }

  /** Draw the last answer in the view that is picked, with the readout where it was. */
  function show() {
    heat = answer && { cells: answer.cells || [], field: answer.field?.grid || null, mode: modeOf(host.options), names: answer.aps || {}, colours: coloursOf(answer) };
    raster = null;
    const was = at;
    at = null;
    if (was) point(was);
    host.redraw();
    host.refresh();
  }

  async function load() {
    const mine = ++asks, band = bandOf(host.options);
    const r = await host.callWS({ type: "sextant/wifi/heat", floor, field: true, ...(band ? { band } : {}) });
    // Switched off, asked again (another floor, scale or band) or another band picked, while it was on its way.
    if (stopped || mine !== asks || band !== bandOf(host.options)) return;
    answer = r;
    show();
  }

  // The signal map changes slowly: a minute between looks is plenty.
  const timer = setInterval(load, 60000);

  return {
    point,

    update({ name, floor: plan, options }) {
      floor = name;
      // Asked again only when what it depends on moved: the floor, its scale (the cells are in plan pixels at that
      // scale) and the band. A label or trails switch is not a reason to.
      const next = `${name}|${plan?.scale ?? ""}|${bandOf(options) || ""}`;
      if (next !== key) { key = next; load(); }
      if (heat && heat.mode !== modeOf(options)) show();
    },

    /** The map, clipped to the rooms. "estimated" is the fitted field (strongest access point at each point), faded
     * where it is only the model; "measured" and "ap" are the measured squares, each a soft spot instead of a box, by
     * signal or by the access point clients were on. The point under the pointer is read out in a label. */
    draw(ctx, m) {
      const r = rasterNow(m.dark), k = m.k;
      if (!r) return;
      ctx.save();
      m.clipRooms();
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(r.canvas, r.x0 - r.t / 2, r.y0 - r.t / 2, r.W * r.t, r.H * r.t);
      ctx.restore();
      if (at && at.idx < r.dbm.length && Number.isFinite(r.dbm[at.idx])) {
        const h = heat;
        // Field keys are "mac|band" ("mac|mixed" before the bands are told apart).
        const name = (key) => { const [mac, b] = String(key).split("|"); return `${h.names?.[mac] || mac}${b && b !== "mixed" ? ` ${b} GHz` : ""}`; };
        const ap = r.aps[r.ap[at.idx]];
        const dbm = Math.round(r.dbm[at.idx]);
        // What was DRAWN decides the words: asked for the estimate with no
        // access point placed, the raster is the measured squares.
        const text = r.estimated
          ? `≈ ${dbm} dBm · ${ap ? `${name(ap)} strongest` : "no access point"} · ${r.conf[at.idx] >= 0.6 ? "measured nearby" : r.conf[at.idx] >= 0.2 ? "estimate" : "model only"}`
          : h.mode === "ap" ? `${ap ? name(ap) : "?"} · ${dbm} dBm measured` : `${dbm} dBm measured${ap ? ` · mostly ${name(ap)}` : ""}`;
        ctx.save();
        ctx.strokeStyle = m.dark ? "#ffffff" : "#1b1f24"; ctx.lineWidth = 2 / k;
        ctx.beginPath(); ctx.arc(at.x, at.y, 5 / k, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();
        m.label(text, at.x, at.y - 14 / k, { px: 10, alpha: 0.95, prio: "focus" });
      }
    },

    render() {
      const r = answer;
      if (!r) return nothing;
      const mode = modeOf(host.options), byAp = mode === "ap";
      const cells = r.cells || [];
      const models = r.field?.models;
      const band = bandOf(host.options);
      const bands = r.bands || [];
      const here = [...new Set(cells.map((c) => c.ap))].sort((a, b) => String(r.aps?.[a] || a).localeCompare(String(r.aps?.[b] || b)));
      return html`<style>
        .wifiramp { display: flex; align-items: center; gap: 6px; font-variant-numeric: tabular-nums; }
        .wifiramp i { flex: 1; height: 10px; min-width: 120px; border-radius: 5px; }
        .wifikeys { display: flex; flex-wrap: wrap; gap: 4px 10px; }
        .wifikeys span { display: inline-flex; align-items: center; gap: 4px; }
        .wifikeys i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
      </style>
        ${ui.uiSegmented({ label: "Wi-Fi signal map", value: mode, options: [
          { value: "estimated", label: "Estimated", title: "The signal everywhere: a model of each placed access point fitted to what was measured, faded where it is only the model" },
          { value: "measured", label: "Measured", title: "Only where phones, watches and proxies have measured it" },
          { value: "ap", label: "Access point", title: "Which access point clients were on, where they measured it" }],
          onChange: (v) => { host.setOption("wifi_heat_mode", v); } })}
        ${bands.length > 1 || band ? ui.uiSegmented({ label: "Band", value: band || "all", options: [
          { value: "all", label: "All", title: "Every band: the strongest access point and band at each point" },
          ...["2.4", "5", "6"].filter((b) => bands.includes(b) || b === band).map((b) => ({ value: b, label: `${b} GHz`, title: `Only ${b} GHz` }))],
          onChange: (v) => host.setOption("wifi_heat_band", v === "all" ? null : v) }) : nothing}
        ${mode === "estimated" && !r.field?.grid ? html`<div class="muted">${band && models && !models[band]
          ? `No estimate for ${band} GHz yet: it needs a dozen measured squares on that band. Showing what was measured.`
          : "No estimate: place the access points on the plan (Edit, Wi-Fi), or select a FRITZ! Mesh node sensor for each tracked client. Showing what was measured."}</div>` : nothing}
        ${!cells.length ? html`<div class="muted">No samples on this floor yet.</div>`
          : byAp ? html`<div class="wifikeys">${here.map((m) => html`<span><i style=${`background:${heat.colours[m]}`}></i>${r.aps?.[m] || m}</span>`)}</div>`
          : html`<div class="wifiramp"><span>-80</span><i style=${`background: linear-gradient(90deg, ${[-80, -72, -65, -58, -50].map((d) => signalColour(d, 0.85)).join(", ")})`}></i><span>-50 dBm</span></div>`}
        ${cells.length ? html`<div class="muted">${mode === "estimated" && r.field?.grid
          ? html`Strong where measured, faded where only the model says${modelText(models) ? html` · typical error ${modelText(models)}` : nothing}`
          : html`${cells.length} measured square${cells.length === 1 ? "" : "s"} on this floor`} · point at the map, or tap it</div>` : nothing}`;
    },

    stop() { stopped = true; clearInterval(timer); },
  };
}

builtin("liveOverlays", {
  id: "wifi_heat", order: 10, admin: true, create,
  toggle: { option: "wifi_heat", label: "Signal", icon: "mdi:wifi-strength-3",
    tip: "The Wi-Fi signal map: how strong the signal is in each square metre, or which access point clients are on there, measured from the proxies, phones, watches and selected FRITZ! Mesh sensors" },
});
