// The Proxies page's Wi-Fi signal by room (sextant-addons.js, proxySections).
import { builtin } from "./sextant-addons.js";

function create({ lit: { html, nothing }, ui, host }) {
  let h = null;   // the last answer of sextant/wifi/heat
  let turn = 0;   // counts loads and stops: an answer to an earlier one is dropped

  async function load() {
    const mine = ++turn;
    const r = await host.hass.callWS({ type: "sextant/wifi/heat", field: true }).catch(() => null);
    if (mine !== turn) return;
    h = r;
    host.refresh();
  }

  async function clear() {
    const mine = turn;
    if (!(await ui.confirmAsync("Start the Wi-Fi signal map over? Every sample so far is dropped. Do this after moving or replacing access points.", { ok: "Start over", danger: true }))) return;
    if (mine !== turn) return;   // the page went while the question stood
    const r = await host.callWS({ type: "sextant/wifi/heat/clear" });
    if (!r) return;   // callWS has said what went wrong; the samples are still there
    ui.toast(host, "Wi-Fi signal map cleared");
    if (mine === turn) await load();
  }

  /** A signal level as a pill: good from -60 dBm up, weak below -70. */
  const dbmPill = (dbm) => html`<span class="pill ${dbm >= -60 ? "ok" : dbm >= -70 ? "warn" : "bad"}">${ui.fmtNum(dbm, 0)} dBm</span>`;

  function render() {
    // (the dBm cells stay on one line: a pill split over two is unreadable)
    if (!h) return nothing;
    const rooms = h.rooms || [];
    const offsets = Object.entries(h.bias || {}).filter(([, v]) => Math.abs(v) >= 0.5);
    return html`<section class="card">
      <h3>Wi-Fi signal by room</h3>
      <p class="small muted">What phones, watches and the proxies on the Wi-Fi actually get, where Sextant has placed them: the median of each room's one-metre squares, weakest first. It is the signal to the access point each one is on. The map itself is on the Live page (the Wi-Fi signal switch).</p>
      ${rooms.length ? html`<div class="wrap"><table class="p-5">
        <tr><th>Room</th><th class="num">Median</th><th class="num">Weakest</th><th>Mostly on</th><th class="num">Squares</th></tr>
        ${rooms.map((r) => html`<tr><td>${r.room} <span class="muted small">${r.floor}<span class="ponly"> · ${r.cells} sq</span></span></td><td class="num nowrap">${dbmPill(r.dbm)}</td><td class="num nowrap">${ui.fmtNum(r.worst, 0)} dBm</td><td>${h.aps?.[r.ap] || r.ap}</td><td class="num">${r.cells}</td></tr>`)}
      </table></div>` : html`<p class="small">No room has enough samples yet. The proxies on the Wi-Fi fill their own squares within minutes; phones and watches fill the rooms people use over a few days.</p>`}
      ${Object.keys(h.field?.models || {}).length ? html`<p class="small muted">The Live page's estimate between the measured squares is a model of each placed access point fitted to them, each Wi-Fi band on its own once it has a dozen squares: ${Object.entries(h.field.models).map(([b, m]) => `${b === "mixed" ? "all bands together" : `${b} GHz`}, walls ${ui.fmtNum(m.wall, 1)} dB and a floor ${ui.fmtNum(m.floor, 0)} dB, typically ${ui.fmtNum(m.rms, 0)} dB off (${m.used} squares)`).join("; ")}. Most of what is left is the devices: a proxy's own transmit strength differs from the next by as much, and one that never moves cannot be told apart from where it is. Phones and watches walking about pin it down.</p>` : nothing}
      <div class="row small muted">${ui.fmtNum(h.samples || 0, 0)} samples so far${offsets.length ? html` · learned offsets: ${offsets.map(([n, v]) => `${n} ${v > 0 ? "+" : ""}${ui.fmtNum(v, 1)} dB`).join(", ")}` : nothing}
        <span class="grow"></span>${ui.uiButton({ label: "Start over", kind: "text", onClick: () => clear(), title: "Drop every sample: after moving or replacing access points" })}</div>
    </section>`;
  }

  return { load, render, stop() { turn++; } };
}

builtin("proxySections", { id: "wifi_rooms", order: 10, admin: true, create });
