// The Wi-Fi access points on the map, and the selected phone's or watch's line to its own, as layers (sextant-addons.js).
import { builtin } from "./sextant-addons.js";

const AP_SIZE = 10;              // a Wi-Fi access point's marker

/** What the access_points layer reads: the controller's access points by MAC, or null when it gives none. */
export const byMac = (data) => (Array.isArray(data?.access_points) ? Object.fromEntries(data.access_points.map((a) => [a.mac, a])) : null);

/** Wi-Fi access points: a round marker with the Wi-Fi fan in it, so it is
 * never mistaken for a proxy (a diamond) - nothing positions by these. One
 * the controller says is offline is red; one it does not know (replaced,
 * or the integration is gone) is orange, like an unmatched proxy. */
function draw(ctx, m) {
  const k = m.k, edit = m.mode === "edit";
  m.items.forEach((ap, index) => {
    if (!ap.cords) return;
    const info = m.data?.[ap.mac];
    const selected = m.selected(index);
    const hovered = m.hovered(index);
    const missing = m.data && !info;
    const face = missing ? "#e0a54a" : info && info.online === false ? "#d9534f" : "#4f5bd5";
    const s = ((selected || hovered) ? AP_SIZE * 1.3 : AP_SIZE) / k;
    const { x, y } = ap.cords;
    ctx.save();
    ctx.globalAlpha = edit ? 1 : 0.9;
    ctx.fillStyle = face; ctx.strokeStyle = selected ? "#ffd166" : "#ffffff"; ctx.lineWidth = (selected ? 3 : 1.5) / k;
    ctx.beginPath(); ctx.arc(x, y, s, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    // The fan: a dot low in the circle and two arcs opening upwards from it.
    const cy = y + s * 0.42;
    ctx.fillStyle = "#ffffff";
    ctx.beginPath(); ctx.arc(x, cy, s * 0.14, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = "#ffffff"; ctx.lineWidth = Math.max(s * 0.16, 1 / k); ctx.lineCap = "round";
    for (const r of [0.42, 0.74]) { ctx.beginPath(); ctx.arc(x, cy, s * r, -Math.PI * 0.78, -Math.PI * 0.22); ctx.stroke(); }
    ctx.restore();
    if (m.options.labels && (edit || hovered || selected)) {
      const name = info?.name || ap.name || ap.mac || "access point";
      const text = !ap.mac ? "Wi-Fi: pick the access point" : !edit && info?.clients != null ? `${name} · ${info.clients} client${info.clients === 1 ? "" : "s"}` : name;
      m.label(text, x, y + (AP_SIZE + 10) / k, { px: 10, alpha: 0.85, prio: selected || hovered ? "focus" : "proxy" });
    }
  });
}

builtin("layers", {
  id: "access_points", order: 20, place: "plan", modes: ["live", "edit"], draw,
  live: ({ data }) => byMac(data),
  list: "access_points", kind: "ap", radius: () => AP_SIZE * 1.3, itemId: (ap) => ap.mac, hit: "before",
  toggle: { option: "access_points", label: "Wi-Fi", icon: "mdi:wifi",
    tip: "Draw the Wi-Fi access points placed on the plan. Point at one (or tap it) for its name and how many clients it has" },
});

/** The selected thing's Wi-Fi link: its selected FRITZ! Mesh node sensor, or
 * its owner's same-kind phone/watch tracker, joined to an AP on this floor. */
function link({ positions, data, floor, selected: ent, scrubbed }) {
  const layout = data?.layout || {}, wifi = data?.wifi || {};
  const cls = (layout.thing_classes || {})[ent], owner = (layout.thing_owners || {})[ent];
  // Scrubbing this thing's history shows a past position; its Wi-Fi link
  // is the current one, so it waits until Live resumes.
  if (!ent || scrubbed) return null;
  // The live payload says which access point each tracker is on now;
  // the snapshot in data is from when the page loaded.
  const cands = wifi.candidates || {}, live = positions?.wifi_aps;
  const apOf = (e, c) => (live ? live[e] : c?.home && c?.ap) || null;
  const meshEntity = layout.thing_mesh_node_entity?.[ent];
  let mac = meshEntity ? live?.[meshEntity] : null;
  if (!meshEntity && owner && (cls === "phone" || cls === "watch")) {
    const pick = (wifi.assigned?.[owner] || []).map((a) => [a.entity, cands[a.entity]])
      .find(([e, c]) => c && apOf(e, c) && /watch/i.test(`${c.name} ${e}`) === (cls === "watch"));
    mac = pick && apOf(...pick);
  }
  const plan = (layout.floor || []).find((f) => f.name === floor);
  const ap = mac && (plan?.access_points || []).find((a) => a.mac === mac && a.cords);
  if (!ap) return null;
  const name = (data.access_points || []).find((a) => a.mac === ap.mac)?.name || ap.name || ap.mac;
  return { ent, x: ap.cords.x, y: ap.cords.y, name };
}

builtin("layers", {
  id: "wifi_link", order: 10, place: "lines", modes: ["live"], live: link,
  draw(ctx, m) {
    const w = m.data, k = m.k, [tx, ty] = m.thing.cords;
    if (!w || w.ent !== m.thing.ent || !Number.isFinite(w.x) || !Number.isFinite(w.y)) return;
    ctx.strokeStyle = "#4f5bd5"; ctx.lineWidth = 2 / k; ctx.lineCap = "round"; ctx.setLineDash([7 / k, 5 / k]);
    ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(w.x, w.y); ctx.stroke(); ctx.setLineDash([]);
    if (m.options.labels) m.label(`Wi-Fi · ${w.name}`, (tx + w.x) / 2, (ty + w.y) / 2 - 10 / k, { px: 9, alpha: 0.85, prio: "other" });
  },
});
