// A person's Wi-Fi trackers on the People card (sextant-addons.js, personSections).
import { builtin } from "./sextant-addons.js";

/** The People card's Wi-Fi pills for one person: the trackers picked for them
 * by hand, read from the plan so a click shows at once (the server's match
 * list is one cycle old), then Sextant's own matches minus any tracker
 * picked for someone or removed (layout wifi_ignored). */
export function wifiPills(layout, wifi, person) {
  const table = layout?.person_wifi || {};
  // An old plan may hold one tracker as a plain string: still that person's pick.
  const manual = [table[person] || []].flat().filter((e) => typeof e === "string");
  const gone = new Set([...Object.values(table).flat(), ...(layout?.wifi_ignored || [])]);
  return [...manual.map((entity) => ({ entity, how: "manual", confidence: 1 })),
          ...((wifi?.assigned || {})[person] || []).filter((w) => w.how !== "manual" && !gone.has(w.entity))];
}

/** The Wi-Fi client trackers (phones, watches on the house's access points) not yet given to anyone. */
function trackerOptions(data, takenAll) {
  const w = data?.wifi || {};
  return Object.entries(w.candidates || {})
    .filter(([e]) => !takenAll.has(e))
    // Several clients share a name ("iPhone" three times): the entity id and the network tell them apart.
    .map(([e, c]) => ({ value: e, label: `${c.name || e} (${e.replace("device_tracker.", "")})${c.ssid ? ` · ${c.ssid}` : ""}${c.ap && w.aps?.[c.ap] ? ` · on ${w.aps[c.ap].name || w.aps[c.ap].room || c.ap}` : c.home ? "" : " · away"}` }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

function render({ lit: { html, nothing }, ui, host, person, name, pet }) {
  const { data, hass } = host;
  const wifiTable = data?.layout?.person_wifi || {};
  const wifiAssigned = wifiPills(data?.layout, data?.wifi, person);
  const wifiManual = wifiAssigned.filter((w) => w.how === "manual").map((w) => w.entity);
  const wifiTaken = new Set(Object.keys({ ...wifiTable, ...(data?.wifi?.assigned || {}) }).flatMap((q) => wifiPills(data?.layout, data?.wifi, q).map((x) => x.entity)));
  const wcands = data?.wifi?.candidates || {};
  const wifiLabel = (e) => wcands[e]?.name || hass?.states?.[e]?.attributes?.friendly_name || e;
  if (pet || !(Object.keys(wcands).length || wifiAssigned.length)) return nothing;

  /** `ignore`: a tracker removed from the person, which Sextant then stops matching to anyone. */
  async function setWifi(trackers, ignore) {
    const r = await host.callWS({ type: "sextant/person/wifi/set", person, trackers, ...(ignore ? { ignore: [ignore] } : {}) });
    if (r) { ui.toast(host, ignore ? "Removed; Sextant will not match it by itself again. Pick it from the list to bring it back" : "Saved; Wi-Fi says home for this person from the next cycle"); host.layoutChanged(); }
  }

  return html`<div class="row"><span class="muted small" title="A Wi-Fi client tracker with an access point (UniFi Network's, for a phone or a watch). Sextant matches them to people by itself from where you are when they are on each access point; pick one here to decide, or remove one that says nothing about them (a laptop left at home) and Sextant stops matching it.">Wi-Fi keeps them home</span>
      ${wifiAssigned.map((w) => html`<span class="pill" title=${w.how === "manual" ? "Chosen here" : w.how === "name" ? "Matched by its name" : `Matched by where ${name} is when it is on each access point (${Math.round((w.confidence || 0) * 100)} %)`}>${wifiLabel(w.entity)}${w.how === "manual" ? "" : html` <span class="muted">· ${w.how === "name" ? "by name" : "learned"}</span>`}
        ${w.how === "manual" ? nothing
          : html`<button class="iconbtn" title="Keep: make Sextant's match the choice" aria-label=${`Keep ${wifiLabel(w.entity)}`} @click=${() => setWifi([...wifiManual, w.entity])}><ha-icon icon="mdi:check" style="--mdc-icon-size: 14px"></ha-icon></button>`}
        <button class="iconbtn" title="Remove: Sextant stops matching it to anyone" aria-label=${`Remove ${wifiLabel(w.entity)}`} @click=${() => setWifi(wifiManual.filter((x) => x !== w.entity), w.entity)}><ha-icon icon="mdi:close" style="--mdc-icon-size: 14px"></ha-icon></button></span>`)}
      ${ui.uiSelect({ label: wifiAssigned.length ? "Add another" : "Pick a tracker", value: "", options: [{ value: "", label: "…" }, ...trackerOptions(data, wifiTaken)], onChange: (v) => { if (v) setWifi([...wifiManual, v]); }, style: "width: 280px" })}
    </div>`;
}

builtin("personSections", { id: "wifi", order: 10, render });
