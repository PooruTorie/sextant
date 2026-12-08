/** The history sheet: a person's, pet's, room's or floor's last 24 hours as a timeline, up from the bottom
 *  on a phone, a panel on the right when wide. The Occupancy tab and the Where card open it. Read only. */
import { LitElement, html, css, nothing } from "./lit.js";
import { sharedStyles, fmtAge, fmtLen, fmtDistance, classIcon, THING_CLASSES, thingName, mapUrlFor, subscribePositions } from "./sextant-ui.js";
import { chipDetail, WHERE_SOURCE, WHERE_ICON, trackedPeople, staysFromHistory, subjectHistory, joinRepeats, modeStays, modeEntityOf,
  awayPlace, clockAt, confidenceLevel, firstName, SHORT_VISIT_SECS, roomTime, hourModes, modeIcon, personTime, awaySpans, emptySpells, partOfDay, thingGroups, ownName, occupancySensorOf, spotInRoom } from "./sextant-occupancy-data.js";
import { thingColor, SextantMap } from "./sextant-map.js";

export const HISTORY_HOURS = 24;

/* The summary: a round icon (amber for a pet), the name, the place large and its floor, then the facts as tinted
   chips, each its own colour; how sure is green, amber or red. A chip's text mixes its colour with the text
   colour, so it reads on a light theme and a dark one. */
export const detailStyles = css`
  .head { display: flex; align-items: center; gap: 10px; }
  .head > div { min-width: 0; overflow-wrap: anywhere; }
  .head.big { gap: 16px; }   /* the sheet: a large face, the place and facts beside it */
  .head.big .avatar { width: 108px; height: 108px; --mdc-icon-size: 56px; }
  img.avatar { object-fit: cover; background: none; }
  img.avatar:not(.broken) + .avatar, img.avatar.broken { display: none; }   /* the icon stands in for a photo that will not load */
  .avatar { flex: none; width: 36px; height: 36px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
    color: var(--c); background: color-mix(in srgb, var(--c) 20%, transparent); --mdc-icon-size: 20px; }
  .who-name { font-size: 12px; font-weight: 500; color: color-mix(in srgb, var(--c) 45%, var(--primary-text-color)); }
  .place { font-size: 15px; font-weight: 500; line-height: 1.3; }
  .place .muted, .floorname { color: var(--secondary-text-color); }
  .place button.room { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; }
  .place button.room:hover { text-decoration: underline; }
  .place button.room:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 4px; }
  .floorname { font-size: 12px; }
  .facts { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; font-size: 12px; }
  .fact { display: inline-flex; align-items: center; gap: 4px; min-width: 0; overflow-wrap: anywhere; padding: 2px 8px 2px 6px; border-radius: 999px;
    color: color-mix(in srgb, var(--c) 40%, var(--primary-text-color)); background: color-mix(in srgb, var(--c) 16%, transparent); }
  /* No color-mix (Safari before 16.4): plain text on a grey chip, the icons keep their colours. */
  @supports not (color: color-mix(in srgb, red, blue)) {
    .fact, .avatar { background: var(--secondary-background-color); }
    .fact, .who-name { color: var(--primary-text-color); }
  }
  .fact ha-icon { flex: none; color: var(--c); --mdc-icon-size: 15px; }
  .why { margin-top: 6px; font-size: 12px; color: var(--secondary-text-color); }
  .hint { font-size: 12px; color: var(--secondary-text-color); }
`;

/** The summary's head: their photo, else a round icon (amber for a pet), the name when given, then ``body``. */
function head(hass, pet, name, icon, body, picture = null, big = false) {
  const who = pet ? "var(--amber-color, #ffc107)" : "var(--primary-color)";
  let src = null;
  try { src = picture && hass?.hassUrl(picture); } catch (e) { /* a malformed picture URL: the icon instead */ }
  return html`<div class=${big ? "head big" : "head"}>
      ${src ? html`<img class="avatar" src=${src} alt="" @load=${(e) => e.target.classList.remove("broken")} @error=${(e) => e.target.classList.add("broken")}>` : nothing}
      <span class="avatar" style=${`--c: ${who}`}><ha-icon icon=${icon || (pet ? "mdi:paw" : "mdi:account")}></ha-icon></span>
      <div>${name ? html`<div class="who-name" style=${`--c: ${who}`}>${name}</div>` : nothing}${body}</div>
    </div>`;
}

/** Where a person or pet is now (``d``, from chipDetail), as a short summary: the place in large type, then small
 *  facts with icons. The numbers behind "Confident" are in its tooltip, and written out under the facts when ``full``
 *  (the history sheet, where a phone has no hover). ``name`` heads it in the popup; the sheet's own title names them,
 *  so the sheet passes ``who`` alone: a spot named after them ("David Bedside Table") drops the name either way. */
export function details(hass, d, pet = false, full = false, name = null, icon = null, onRoom = null, who = name) {
  if (!d) return head(hass, pet, name, icon, html`<div class="hint">No Sextant location sensor found.</div>`, null, full);

  const away = awayPlace(d);
  const room = d.outside ? "Outside" : d.room && d.room !== "unknown" ? d.room : away || "Somewhere unknown";
  const floor = !d.outside && d.floor && d.floor !== "unknown" ? d.floor
    : away && away !== "Home" && d.homeDistance != null ? `${fmtDistance(d.homeDistance, hass)} from home` : null;
  // A pet is its own tag: "Tracked by Cat" says nothing.
  const device = pet ? null : d.thing ? (THING_CLASSES.find(([k]) => k && k === d.thingClass) || [])[1] || d.thing : d.tracker;
  // A locked phone says so with its icon; a locked laptop or tablet keeps "(locked)", there is no icon for each.
  const phoneLocked = !pet && d.locked && !d.paired && (classIcon(d.thingClass) || "mdi:cellphone") === "mdi:cellphone";
  let src = WHERE_SOURCE[d.source] || d.source;
  if (d.source === "wifi" && d.accessPoint) src += ` (${d.accessPoint})`;
  if (d.source === "gps" && d.gpsAccuracy != null) src += ` (±${fmtLen(d.gpsAccuracy, hass, 0)})`;
  const ago = d.heardAt ? (Date.now() - d.heardAt) / 1000 : null;
  const status = d.presence && d.presence !== "here" ? d.presence : null;   // quiet or away: say so beside the age
  const heard = ago == null ? status || src : `${ago < 60 ? "Heard just now" : `Heard ${fmtAge(ago).split(" ")[0]} ago`}${status ? ` (${status})` : ""}`;
  const pct = (x) => `${Math.round(x * 100)}%`;
  const shown = d.settled ?? d.conf;
  const level = shown == null ? null : confidenceLevel(Math.round(shown * 100) / 100);   // the word agrees with the rounded figure
  const why = d.conf == null ? "" : d.settled == null || pct(d.settled) === pct(d.conf) ? `Confidence ${pct(d.conf)}` : `Confidence ${pct(d.settled)} over the stay, ${pct(d.conf)} this moment`;
  const fact = (icon, text, colour, title = text) => text ? html`<span class="fact" style=${`--c: ${colour}`} title=${title}><ha-icon icon=${icon}></ha-icon>${text}</span>` : nothing;
  const place = html`
        <div class="place">${onRoom && floor && room === d.room ? html`<button class="room" aria-label=${`${room}: history`} @click=${() => onRoom(d.room, d.floor)}>${room}</button>` : room}${d.spot && !d.outside ? html`<span class="muted"> · ${spotInRoom(d.spot, d.room, who)}${d.spotSince ? ` (${fmtAge((Date.now() - d.spotSince) / 1000)})` : ""}</span>` : nothing}</div>
        ${floor ? html`<div class="floorname">${floor}</div>` : nothing}`;
  const facts = html`<div class="facts">
      ${fact("mdi:clock-outline", d.since ? fmtAge((Date.now() - d.since) / 1000) : null, "var(--blue-color, #2196f3)", d.outside ? "Out for" : "Here for")}
      ${d.shutIn ? fact("mdi:door-closed-lock", "Shut in", "var(--teal-color, #009688)", "The door shut with them inside: Sextant holds them in this room until it opens, or until they are heard clearly elsewhere for a while") : nothing}
      ${fact(WHERE_ICON[d.source] || "mdi:help-circle-outline", heard, "var(--purple-color, #926bc7)", `${heard} · ${src}`)}
      ${level ? fact(level.icon, level.word, level.colour, why) : nothing}
      ${d.activity ? fact(d.activity.icon, d.activity.label, d.activity.key === "still" ? "var(--blue-color, #2196f3)" : "var(--orange-color, #ff9800)", `Collar says ${d.activity.label.toLowerCase()}`) : nothing}
      ${d.points != null ? fact("mdi:trophy-outline", `${Math.round(d.points)} pts`, "var(--amber-color, #ffc107)", `Activity points over the last 24 hours: ${d.rank === 1 && d.points > 0 && !d.tied ? "the most" : `${d.tied ? "joint " : ""}#${d.rank}`} of ${d.of}`) : nothing}
      ${fact(pet ? "mdi:paw" : d.paired ? "mdi:vector-combine" : phoneLocked ? "mdi:cellphone-lock" : classIcon(d.thingClass) || "mdi:cellphone", device && d.paired ? `${device} + Watch` : device && d.locked && !phoneLocked ? `${device} (locked)` : device, "var(--secondary-text-color)", d.paired ? `Placed by ${device}, with the worn watch` : `Tracked by ${device}${d.locked ? " (locked)" : ""}`)}
    </div>`;
  const hIcon = icon || classIcon(d.thingClass);
  // The sheet: the facts beside the face, the confidence line under both; the hover popup is narrow, so facts under it.
  return full ? html`${head(hass, pet, name, hIcon, html`${place}${facts}`, d.picture, true)}${why ? html`<div class="why">${why}</div>` : nothing}`
    : html`${head(hass, pet, name, hIcon, place, d.picture)}${facts}`;
}

/** A person's or pet's round face on a room's sheet: their photo, else their initial (a paw for a pet) in their colour. */
function face(hass, p, onOpen) {
  const pic = p.id && hass?.states?.[p.id]?.attributes?.entity_picture;
  let src = null;
  try { src = pic && hass?.hassUrl(pic); } catch (e) { /* a malformed picture URL: the initial instead */ }
  const inner = html`${src ? html`<img src=${src} alt="" @load=${(e) => e.target.classList.remove("broken")} @error=${(e) => e.target.classList.add("broken")}>` : nothing}
      <span class="letter">${p.pet ? html`<ha-icon icon="mdi:paw"></ha-icon>` : p.name.slice(0, 1).toUpperCase()}</span>`;
  return onOpen ? html`<button class="face" title=${p.name} aria-label=${`${p.name}: history`} style=${`--c: ${thingColor(p.name)}`} @click=${onOpen}>${inner}</button>`
    : html`<span class="face" title=${p.name} style=${`--c: ${thingColor(p.name)}`}>${inner}</span>`;
}

const NOT_KNOWN = new Set(["unknown", "unavailable"]);

const hourName = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric" });

/** A lane's time: hours and minutes, or minutes ("8h 38m", "48m"); a day's lanes need no seconds. */
export const laneTime = (secs) => (secs < 60 ? "<1m" : secs < 3600 ? `${Math.floor(secs / 60)}m` : fmtAge(secs));

class SextantHistory extends LitElement {
  static properties = { hass: { attribute: false }, layout: { attribute: false }, _subject: { state: true }, _hist: { state: true },
    _page: { state: true }, _who: { state: true }, _positions: { state: true }, _mapBig: { state: true }, _allRooms: { state: true } };

  constructor() {
    super();
    this._subject = null;       // what the sheet is for: {kind: "person"|"room"|"floor", ...}
    this._hist = null;          // {people: [{name, pet, stays}], modes} | {error} | {untracked} | null while loading
  }

  /** Opens the sheet for ``subject``; ``opener`` gets the focus back when it closes. */
  async open(subject, opener = null) {
    this._opener = opener;
    this._subject = subject;
    this._hist = null; this._page = 0; this._who = null; this._positions = null; this._mapBig = false; this._allRooms = false;
    if (subject.kind === "person") this._subscribe(); else this._unsubscribe();
    const token = (this._token = {});
    const all = trackedPeople(this.hass?.states);
    const people = subject.kind === "person" ? all.filter((p) => p.name === subject.name) : all;
    // A pet known only by its tag has no room sensors of its own, so no history to read.
    if (subject.kind === "person" && !people.length) { this._hist = { untracked: true }; return; }
    // The Where card and the room chip have no layout: read it (any user may) for the rooms' modes, and for a
    // person's things and their names.
    let data = null;
    if (subject.kind === "person" || !this.layout) {
      try { data = await this.hass.callWS({ type: "sextant/layout/get" }); } catch (e) { /* no modes, no things */ }
      if (token !== this._token) return;
    }
    this._data = data;
    const layout = this.layout || data?.layout;
    // A room's sheet also shows its modes ("Eilee's Room → Sleep"), from its mode entity; a floor's does not.
    const modes = subject.kind !== "room" ? [] : (layout?.floor || []).flatMap((f) => (f.zones || []).map((z) => {
      const ent = modeEntityOf(z.mode_entity), label = typeof z.mode_label === "string" ? z.mode_label.trim().slice(0, 40) || null : null;
      return ent && z.entity_id && f.name === subject.floor && z.entity_id === subject.room
        ? { room: z.entity_id, floor: f.name, ent, label, option: /^(input_)?select\./.test(ent) } : null;
    })).filter(Boolean);
    const now = Date.now() / 1000;
    try {
      // Home Assistant's recorder keeps every state of the room and floor sensors, and any user may read it.
      // A person's sheet reads everyone's, for who they were with; everyone's person entity, for their time away.
      const ids = [...all.flatMap((p) => [p.room, p.floor, p.id]), ...modes.map((m) => m.ent)];
      const r = ids.length ? await this.hass.callWS({
        type: "history/history_during_period", start_time: new Date((now - HISTORY_HOURS * 3600) * 1000).toISOString(),
        entity_ids: [...new Set(ids)], minimal_response: true, no_attributes: true, significant_changes_only: false,
      }) : {};
      // The room's occupancy sensor carries its mode as an attribute (rooms.py's mode_of), recorded whatever the
      // recorder does with the mode entity itself (media players are often left out): read with attributes, the
      // mode's history comes from there.
      const occ = subject.kind === "room" ? occupancySensorOf(this.hass.states, subject.room, subject.floor, this.hass.entities) : null;
      const ro = occ ? await this.hass.callWS({
        type: "history/history_during_period", start_time: new Date((now - HISTORY_HOURS * 3600) * 1000).toISOString(),
        entity_ids: [occ], minimal_response: false, no_attributes: false, significant_changes_only: false,
      }) : null;
      if (token !== this._token) return;
      const end = Date.now() / 1000;
      this._hist = { end, occ, pid: subject.kind === "person" ? people[0].id : null, away: subject.kind === "person" ? awaySpans(r?.[people[0].id], end) : [],
        people: all.map((p) => ({ id: p.id, name: p.name, pet: p.pet, roomEnt: p.room, floorEnt: p.floor, stays: staysFromHistory(r?.[p.room], r?.[p.floor], end),
          away: p.pet ? [] : awaySpans(r?.[p.id], end) })),   // a pet's person entity need not mean home
        // A sensor the recorder leaves out has no rows: the mode entity's history is all there is.
        // A sensor state with no mode attribute yet (a reload) is not known, rather than no mode.
        modes: ro?.[occ]?.length ? modeStays(ro[occ].map((x) => ({ s: NOT_KNOWN.has(x.s) || !("mode" in (x.a || {})) ? "unknown" : x.a.mode ?? "", lu: x.lu })), null, true, end)
          .map((s) => ({ ...s, room: subject.room, floor: subject.floor }))
          : modes.flatMap((m) => modeStays(r?.[m.ent], m.label, m.option, end).map((s) => ({ ...s, room: m.room, floor: m.floor }))) };
    } catch (e) {
      if (token === this._token) this._hist = { error: e?.message || String(e) };
    }
  }

  /** From a person's sheet to their room's, in the same open sheet; the clicked name is gone, so focus Close. */
  async _toRoom(room, floor) {
    const done = this.open({ kind: "room", room, floor }, this._opener);
    await this.updateComplete;
    this.shadowRoot?.querySelector("dialog.sheet .close")?.focus();
    await done;
  }

  /** From a room's sheet to a person's or pet's, the same way. */
  async _toPerson(p) {
    const done = this.open({ kind: "person", name: p.name, label: p.pet ? p.name : firstName(p.name), pet: p.pet }, this._opener);
    await this.updateComplete;
    this.shadowRoot?.querySelector("dialog.sheet .close")?.focus();
    await done;
  }

  close() {
    this.shadowRoot?.querySelector("dialog.sheet")?.close();   // while modal, the page behind it takes no focus
    this._subject = null; this._hist = null; this._token = null; this._data = null; this._dropAwayMap();
    this._unsubscribe();
    if (this._opener?.isConnected) this._opener.focus();   // gone when its row changed while the sheet was open
  }

  connectedCallback() {
    super.connectedCallback();
    if (this._subject?.kind === "person" && !this._unsub) this._subscribe();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._unsubscribe();
    this._plan?.destroy(); this._plan = null;
  }

  /** The live positions, for the person's map: slim rows, or with each receiver's distance while the map is open. */
  _subscribe() {
    this._unsubscribe();
    const sub = (this._sub = {});   // rows from a subscription being dropped (slim after detail) are not shown
    subscribePositions(this, (p) => { if (this._sub === sub) this._positions = p?.positions || []; }, undefined, { detail: !!this._mapBig });
  }

  _unsubscribe() {
    this._sub = null;
    if (this._unsub) { this._unsub.then((u) => u()).catch(() => {}); this._unsub = null; }
  }

  _toggleMap() {
    this._mapBig = !this._mapBig;
    this._subscribe();
  }

  /** What the person's map shows, or null for none: their floor from the layout, its plan, their room and their row. */
  _mapView(s, d) {
    const data = this._data, layout = data?.layout || this.layout;
    if (!d || d.outside || !d.room || !d.floor) return null;
    const floor = (layout?.floor || []).find((f) => f.name === d.floor);
    if (!floor || !(floor.zones || []).some((z) => z.entity_id === d.room || z.zone_id === d.room)) return null;
    // A Wi-Fi or GPS place has no thing, so no position: the room alone.
    const row = d.thing ? (this._positions || []).find((p) => p.ent === d.thing && p.floor === d.floor && p.cords) : null;
    const radii = this._mapBig && Array.isArray(row?.radii) ? row.radii : [];
    return { floor, url: mapUrlFor(floor.name, data?.maps, floor.map_sha), room: d.room, row, radii, scale: floor.scale || null };
  }

  _mapBlock(s, v) {
    if (!v) return nothing;
    const who = s.label || s.name, big = this._mapBig;
    const near = v.radii.length && v.scale ? Math.min(...v.radii.map((r) => Number(r[2]) || Infinity)) / v.scale : null;
    return html`<div class="mapblock"><canvas class="plan" role="img" aria-label=${`${who} on the ${v.floor.name} plan, in ${v.room}`}></canvas>
        ${v.row ? html`<button class="maptap" aria-expanded=${big ? "true" : "false"} aria-label=${big ? "Close the receivers" : `Receivers that heard ${who}`}
          @click=${() => this._toggleMap()}><span class="pill"><ha-icon icon=${big ? "mdi:close" : "mdi:access-point"}></ha-icon>${big ? "Close" : "Receivers"}</span></button>`
          : html`<div class="maptap" aria-hidden="true"></div>`}
      </div>
      ${big && v.radii.length ? html`<div class="mapcap">${v.radii.length} ${v.radii.length === 1 ? "receiver" : "receivers"} heard ${who}${near != null && isFinite(near)
        ? ` · nearest ${fmtLen(near, this.hass, 1)}` : ""}</div>` : nothing}`;
  }

  /** Home Assistant's own map card at someone's GPS position while they are away: built once per entity. */
  _awayMapBlock(entity) {
    if (entity !== this._awayFor) this._dropAwayMap();
    if (!entity) return nothing;
    if (!this._awayToken) this._buildAwayMap(entity, (this._awayFor = entity, this._awayToken = {}));
    if (this._awayCard) this._awayCard.hass = this.hass;
    return this._awayCard ? html`<div class="awaymap">${this._awayCard}</div>` : nothing;
  }

  /** Forgets the map card and any build still under way (the token is what a build checks before it lands). */
  _dropAwayMap() { this._awayFor = null; this._awayCard = null; this._awayToken = null; }

  async _buildAwayMap(entity, token) {
    const config = { type: "map", entities: [{ entity }], default_zoom: 13, hours_to_show: 0, aspect_ratio: "4:3" };
    let el;
    try {
      if (customElements.get("hui-card")) {   // HA's card wrapper: it loads the map card itself
        el = document.createElement("hui-card");
        el.hass = this.hass; el.config = config; el.load?.();
      } else {
        const helpers = await window.loadCardHelpers();
        el = helpers.createCardElement(config);
        el.addEventListener("ll-rebuild", (e) => { e.stopPropagation(); if (this._awayToken === token) { this._dropAwayMap(); this.requestUpdate(); } });
      }
    } catch (e) {
      if (this._awayToken === token) this._dropAwayMap();   // no map now; the next update tries again, the place line still says where
      return;
    }
    if (this._awayToken !== token) return;
    el.hass = this.hass;
    this._awayCard = el;
    this.requestUpdate();
  }

  /** Draws the person's map on its canvas: a map per canvas, made when it appears and dropped when it goes. */
  _drawPlan(s, v) {
    const canvas = this.shadowRoot?.querySelector("canvas.plan");
    if (canvas !== this._plan?.canvas) {
      this._plan?.destroy();
      this._plan = canvas ? new SextantMap(canvas, { fetch: (url) => this.hass.fetchWithAuth(url) }) : null;
      this._planKey = null;
    }
    if (!this._plan || !v) return;
    const big = this._mapBig, m = this._plan;
    // Only the receivers that heard them, and while open: the lines end on them.
    const heard = big ? (v.floor.receivers || []).filter((r) => r.cords && v.radii.some(([x, y]) => Math.abs(x - r.cords.x) < 1 && Math.abs(y - r.cords.y) < 1)) : [];
    m.setFloor({ ...v.floor, receivers: heard, remarks: [] }, v.url);
    m.setOptions({ labels: true, subzones: false, trails: false, cluster: false, receivers: big, links: big, linkLabels: false, focus: s.name });   // the lines' metres crowd a 300px map (David, 2026-12-03)
    // Their face for the dot, in their colour: keyed by name, so the map's colour is the lanes' one.
    const pic = s.picture || this.hass?.states?.[this._hist?.pid]?.attributes?.entity_picture;
    let src = null;
    try { src = pic && this.hass.hassUrl(pic); } catch (e) { /* no photo: the initials */ }
    if (src !== this._faceSrc) { this._faceSrc = src; this._face = src ? Object.assign(new Image(), { src, onload: () => this._plan?.invalidate() }) : null; }
    m.setThings(v.row ? [{ ...v.row, ent: s.name, label: s.label || s.name, icon: this._face, radii: v.radii }] : []);
    // They sit in the middle, about 4 m each way; a tap widens it to the receivers that heard them, mirrored so they stay in
    // the middle. Re-centred once they are half a metre off it. With no position (Wi-Fi, GPS) or no scale, their room fills the view.
    const c = v.row?.cords, R = 4 * (v.scale || 0), at = c && R ? c : null;
    const key = `${v.floor.name}|${v.room}|${!!at}|${big}|${heard.map((r) => r.entity_id).join(",")}`;
    const off = at && this._planAt ? Math.hypot(at[0] - this._planAt[0], at[1] - this._planAt[1]) > R / 8 : !!at;
    if (key !== this._planKey || off) {
      this._planKey = key; this._planAt = at;
      if (at) m.setFocusZone(null, 0.1, [{ x: c[0] - R, y: c[1] - R }, { x: c[0] + R, y: c[1] + R },
        ...heard.flatMap((r) => [r.cords, { x: 2 * c[0] - r.cords.x, y: 2 * c[1] - r.cords.y }])]);
      else m.setFocusZone(v.room, 0.1, heard.map((r) => r.cords));
    }
  }

  updated(changed) {
    this._drawPlan(this._subject || {}, this._view);
    if (changed.get("_subject") === null && this._subject) {
      const dlg = this.shadowRoot?.querySelector("dialog.sheet");
      if (dlg && !dlg.open) dlg.showModal();
      dlg?.querySelector(".close")?.focus();
    }
  }

  static styles = [sharedStyles, detailStyles, css`
    :host { display: contents; }
    /* A modal <dialog>: it keeps Tab inside and closes on Escape. */
    .sheet { position: fixed; inset: auto 0 0 0; margin: 0; padding: 0; border: 0; width: 100%; max-width: none; box-sizing: border-box; max-height: 80vh; flex-direction: column;
      background: var(--card-background-color); color: var(--primary-text-color); border-radius: 16px 16px 0 0; box-shadow: 0 -4px 20px rgba(0, 0, 0, 0.3);
      padding-bottom: env(safe-area-inset-bottom, 0px); text-align: start; }
    @media (min-width: 601px) { .sheet { inset: 0 0 0 auto; width: 400px; height: 100%; max-height: none; border-radius: 0; box-shadow: -4px 0 20px rgba(0, 0, 0, 0.3); } }
    .sheet[open] { display: flex; }
    .sheet::backdrop { background: rgba(0, 0, 0, 0.4); }
    .sh { display: flex; align-items: flex-start; gap: 8px; padding: 14px 16px 8px; border-bottom: 1px solid var(--divider-color); }
    .sh div { flex: 1; min-width: 0; }
    .sh b { display: block; font-size: 16px; }
    .sh small { color: var(--secondary-text-color); font-size: 12px; }
    /* Fills the sheet, so only the backdrop is a click on the dialog itself (which closes it). */
    .sb { flex: 1; min-height: 0; overflow-y: auto; padding: 8px 16px 16px; font-size: 13px; }
    .now { padding: 10px 0 12px; margin-bottom: 4px; border-bottom: 1px solid var(--divider-color); }
    /* The history: a timeline, a ring on a line for each move, newest at the top. */
    .tl { position: relative; list-style: none; margin: 6px 0 0; padding: 0 0 0 22px; font-size: 14px; }
    /* The line runs from each dot to the next one, so a wrapped last row has none hanging below its dot. */
    .ev:not(:last-child)::after { content: ""; position: absolute; left: -16px; top: 24px; bottom: -12px; width: 2px; background: var(--divider-color); }
    .ev { position: relative; display: flex; align-items: baseline; gap: 10px; padding: 7px 0; }
    .ev::before { content: ""; position: absolute; left: -21px; top: 12px; width: 8px; height: 8px; border-radius: 50%;
      border: 2px solid var(--who, var(--primary-color)); background: var(--card-background-color); }
    .ev.cur::before { background: var(--who, var(--primary-color)); }
    .ev.nowhere::before { border-color: var(--secondary-text-color); }
    .ev .t, .ev .d, .ev .from, .ev small { color: var(--secondary-text-color); }
    .ev .t { flex: none; min-width: 64px; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .ev .what { flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .ev .d { flex: none; white-space: nowrap; font-size: 12px; }
    .ev.cur .d { color: var(--primary-color); }
    .ev.nowhere .to { color: var(--secondary-text-color); font-style: italic; }
    .lbl { margin: 14px 0 6px; font-size: 11px; letter-spacing: 0.04em; text-transform: uppercase; color: var(--secondary-text-color); }
    .lbl.warn { color: var(--warning-color, #ffa600); }
    /* A room's now card: the faces of who is here, overlapping, then how long it has been occupied. */
    .rnow { display: flex; align-items: center; gap: 14px; }
    .rnow > div:last-child { min-width: 0; }
    .faces { display: flex; flex: none; }
    .face { position: relative; width: 56px; height: 56px; margin-left: -14px; border-radius: 50%; overflow: hidden; display: flex; align-items: center;
      justify-content: center; border: 2px solid var(--card-background-color); background: var(--c); color: #fff; font-size: 22px; font-weight: 700; --mdc-icon-size: 28px; }
    .face:first-child { margin-left: 0; }
    button.face { padding: 0; font-family: inherit; cursor: pointer; }
    button.face:focus-visible, button.ln:focus-visible, button.fewer:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    button.ln, button.fewer { font: inherit; background: none; border: 0; padding: 0; text-align: left; cursor: pointer; }
    button.fewer { color: var(--primary-color); }
    button.ln:hover, button.fewer:hover { text-decoration: underline; }
    .face.none { background: var(--secondary-background-color); color: var(--secondary-text-color); }
    .face img { width: 100%; height: 100%; object-fit: cover; }
    .face img:not(.broken) + .letter, .face img.broken { display: none; }
    /* Two charts side by side, swiped between, or picked with the pills over them. */
    .pills, .who { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0 8px; }
    .who + .who { margin-top: 0; }
    .pills button, .who button { font: inherit; font-size: 13px; padding: 6px 12px; border-radius: 999px; cursor: pointer; color: var(--primary-text-color);
      border: 1px solid var(--c, var(--divider-color)); background: none; }
    .pills button.on, .who button.on { background: var(--c, var(--primary-color)); border-color: var(--c, var(--primary-color)); color: var(--text-primary-color, #fff); }
    .pages { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; scrollbar-width: none; overscroll-behavior-x: contain; }
    .pages::-webkit-scrollbar { display: none; }
    .page { flex: 0 0 100%; min-width: 0; scroll-snap-align: start; box-sizing: border-box; }
    .lane { display: flex; align-items: center; gap: 8px; margin: 6px 0; font-size: 12px; }
    .lane .ln, .bar .ln { flex: none; width: 72px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: color-mix(in srgb, var(--c) 45%, var(--primary-text-color)); }
    .track { position: relative; flex: 1; height: 14px; border-radius: 4px; background: var(--secondary-background-color); }
    .track i { position: absolute; top: 0; bottom: 0; border-radius: 3px; background: var(--c); }
    .track b, .key .away { position: absolute; top: 0; bottom: 0; --h: color-mix(in srgb, var(--secondary-text-color) 65%, transparent);
      background: repeating-linear-gradient(45deg, var(--h) 0 1px, transparent 1px 4px), repeating-linear-gradient(-45deg, var(--h) 0 1px, transparent 1px 4px); }
    .key { display: flex; align-items: center; gap: 6px; margin: 6px 0 0 80px; font-size: 11px; color: var(--secondary-text-color); }
    .key .away { position: relative; display: inline-block; width: 14px; height: 10px; border-radius: 2px; background-color: var(--secondary-background-color); }
    .axis { display: flex; justify-content: space-between; font-size: 11px; color: var(--secondary-text-color); }
    .lanes + .axis { margin-left: 80px; }
    .lane .v { flex: none; width: 48px; white-space: nowrap; text-align: end; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    .lanes.timed + .axis { margin-right: 56px; }
    .tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
    .tiles div { padding: 10px; border-radius: 10px; background: var(--secondary-background-color); }
    .tiles b { display: block; font-size: 17px; }
    .tiles small { color: var(--secondary-text-color); font-size: 11px; }
    .sum { margin-top: 8px; font-size: 12px; color: var(--secondary-text-color); }
    /* A person's plan: their room, their face on their position; a tap adds lines to
       the receivers that heard them. The canvas pans and zooms on its own, so a button over it takes the touch and the
       sheet still scrolls under a finger. */
    .mapblock { position: relative; margin: 12px 0; border-radius: 12px; overflow: hidden; border: 1px solid var(--divider-color); }
    .awaymap { margin: 4px 0 8px; }
    .mapblock canvas { display: block; width: 100%; height: 300px; --sextant-map-bg: var(--card-background-color, #fff); }
    .mapblock .maptap { position: absolute; inset: 0; width: 100%; padding: 0; border: 0; background: none; }
    .mapblock button.maptap { cursor: pointer; }
    .mapblock .maptap:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; border-radius: 12px; }
    .maptap .pill { position: absolute; right: 8px; bottom: 8px; display: inline-flex; align-items: center; gap: 4px; padding: 3px 9px 3px 7px; border-radius: 999px;
      font: inherit; font-size: 12px; color: var(--primary-text-color); border: 1px solid var(--divider-color);
      background: color-mix(in srgb, var(--card-background-color, #fff) 85%, transparent); --mdc-icon-size: 14px; }
    .maptap .pill ha-icon { color: var(--purple-color, #926bc7); }
    .mapcap { margin: -6px 0 10px; font-size: 12px; color: var(--secondary-text-color); }
    .hours { display: flex; align-items: flex-end; gap: 2px; height: 64px; position: relative; }
    .hours span { flex: 1; height: 100%; display: flex; align-items: flex-end; outline: none; }
    .hours span:focus-visible i { outline: 2px solid var(--primary-color); outline-offset: 1px; }
    .hours i { flex: 1; min-height: 2px; border-radius: 2px; background: var(--divider-color); }
    .hours span:is(:hover, :focus) i { filter: brightness(1.25); }
    /* The hour and its minutes, centred over the graph (not the bar), so it fits a narrow phone. */
    .hours span:is(:hover, :focus)::after { content: attr(data-tip); position: absolute; bottom: calc(100% + 4px); left: 50%; transform: translateX(-50%); z-index: 2; white-space: nowrap;
      padding: 3px 8px; border-radius: 6px; font-size: 12px; pointer-events: none; background: var(--primary-text-color); color: var(--card-background-color, #1c1c1c); }
    /* One label at a time: the pointer's, while it is over the graph. */
    .hours:hover span:focus:not(:hover)::after { display: none; }
    .hours i.on { background: var(--sx-pets); }
    /* The last column is the hour still running: hatched behind the bar, so a short bar reads as unfinished. */
    .hours span:last-child { border-radius: 2px; background: repeating-linear-gradient(45deg, var(--divider-color) 0 1.5px, transparent 1.5px 6px); }
    .hours, .hkey { --sx-people: #7fc8f5; --sx-pets: #3672ad; }
    /* Under each hour's bar, the room's mode for most of that hour. */
    .hmodes { display: flex; gap: 2px; margin-top: 3px; color: var(--amber-color, #ffc107); }
    .hmodes span { flex: 1; min-width: 0; display: flex; justify-content: center; }
    .hmodes ha-icon { --mdc-icon-size: 12px; }   /* 25 columns on a 320 px sheet are ~11.5 px apart */
    .hkey { display: flex; gap: 12px; font-size: 12px; color: var(--secondary-text-color); margin-top: 4px; }
    .hkey i { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 4px; }
    .bar { display: flex; align-items: center; gap: 8px; margin: 6px 0; font-size: 12px; }
    .bar .track i { left: 0; }
    .bar .v { flex: none; width: 52px; text-align: end; font-variant-numeric: tabular-nums; }
    /* A person's things: those with them as chips in a green box, the rest as rows with where they are. */
    .withbox { margin-top: 12px; padding: 10px 12px; border-radius: 12px; --c: var(--success-color, #43a047);
      background: color-mix(in srgb, var(--c) 12%, transparent); border: 1px solid color-mix(in srgb, var(--c) 35%, transparent); }
    .withbox .lbl { margin-top: 0; color: color-mix(in srgb, var(--c) 60%, var(--primary-text-color)); }
    .withbox .facts { margin-top: 0; }
    .thing { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--divider-color); font-size: 14px; }
    .thing:last-of-type { border-bottom: 0; }
    .thing ha-icon { flex: none; color: var(--secondary-text-color); --mdc-icon-size: 22px; }
    .thing .n { flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .thing .n small, .thing .d { display: block; font-size: 12px; color: var(--secondary-text-color); }
    .thing .d { flex: none; display: inline; }
    .thing.quiet ha-icon, .thing.quiet .d { color: var(--warning-color, #ffa600); }
  `];

  _goPage(i) {
    const el = this.shadowRoot?.querySelector(".pages");
    el?.scrollTo({ left: i * el.clientWidth, behavior: "smooth" });
    this._page = i;
  }

  _onPages(e) {
    const el = e.currentTarget, i = Math.round(Math.abs(el.scrollLeft) / (el.clientWidth || 1));
    if (i !== this._page) this._page = i;
  }

  /** Lanes over the last hours, one per {label, c, spans, away?}, with the time axis under them; ``away`` spans are
   *  cross-hatched on every track, a lane's own ``away`` on its track only. */
  _lanes(lanes, from, span, now, away = []) {
    const pos = ([a, b]) => `left: ${((Math.max(a, from) - from) / span) * 100}%; width: ${((b - Math.max(a, from)) / span) * 100}%`;
    const recent = (list) => (list || []).filter(([a, b]) => b > from);
    away = recent(away);
    const anyAway = away.length || lanes.some((l) => recent(l.away).length);
    const ticks = [0, 1, 2, 3].map((i) => from + (i * span) / 4);
    const timed = lanes.some((l) => l.secs != null);   // a person's lanes end in their time there; a room's do not
    return html`<div class=${timed ? "lanes timed" : "lanes"}>${lanes.map((l) => { const spans = l.spans.filter(([a, b]) => b > a);
        return html`<div class="lane" style=${`--c: ${l.c}`}>${l.open ? html`<button class="ln" title=${l.title || l.label} aria-expanded="false"
          aria-label=${`${l.label}: ${l.title}. Show every room`} @click=${l.open}>${l.label}</button>` : html`<span class="ln" title=${l.title || l.label}>${l.label}</span>`}
          <span class="track" role="img" aria-label=${`${l.title || l.label}: ${spans.map(([a, b]) => `${clockAt(a, now)} to ${clockAt(b, now)}`).join(", ")}${recent(l.away).length
            ? `; away ${recent(l.away).map(([a, b]) => `${clockAt(Math.max(a, from), now)} to ${clockAt(b, now)}`).join(", ")}` : ""}`}>${(l.away ? recent(l.away) : away).map((s) => html`<b style=${pos(s)}></b>`)}${spans.map(([a, b]) => html`<i style=${`left: ${((a - from) / span) * 100}%; width: max(2px, ${((b - a) / span) * 100}%)`}></i>`)}</span>${timed
          ? html`<span class="v">${l.secs != null ? laneTime(l.secs) : ""}</span>` : nothing}</div>`; })}</div>
      <div class="axis">${ticks.map((x) => html`<span>${hourName(x)}</span>`)}<span>now</span></div>
      ${anyAway ? html`<div class="key" role="img" aria-label=${!away.length ? "Cross-hatched: away" : `Away: ${away.map(([a, b]) => `${clockAt(Math.max(a, from), now)} to ${clockAt(b, now)}`).join(", ")}`}><span class="away"></span>away</div>` : nothing}`;
  }

  /** Bars of time, one per {label, c, secs}, the longest full width. */
  _bars(bars) {
    const most = Math.max(...bars.map((b) => b.secs), 1);
    return bars.map((b) => html`<div class="bar" style=${`--c: ${b.c}`}>${b.open ? html`<button class="ln" title=${b.title || b.label} aria-label=${`${b.title || b.label}: history`} @click=${b.open}>${b.label}</button>`
      : html`<span class="ln" title=${b.title || b.label}>${b.label}</span>`}<span class="track"><i style=${`width: ${(b.secs / most) * 100}%`}></i></span>
      <span class="v">${fmtAge(b.secs)}</span></div>`);
  }

  /** Charts a swipe apart, with a pill for each over them; ``pages`` is [[label, content]]. */
  _pages(pages) {
    return html`<div class="pills" role="group" aria-label="Charts">${pages.map(([l], i) => html`<button class=${this._page === i ? "on" : ""}
        aria-pressed=${this._page === i ? "true" : "false"} @click=${() => this._goPage(i)}>${l}</button>`)}</div>
      <div class="pages" @scroll=${this._onPages}>${pages.map(([l, pg]) => html`<section class="page" aria-label=${l}>${pg}</section>`)}</div>`;
  }

  /** Every room's lane, or the top 6 and Other; the focus goes to the button that replaces the one pressed. */
  async _showRooms(all) {
    this._allRooms = all;
    await this.updateComplete;
    this.shadowRoot?.querySelector(all ? "button.fewer" : ".lane button.ln")?.focus();
  }

  /** A person's last hours: a lane for each room they were in, ending in their time there, and a line of totals. */
  _person(s, h, now) {
    const end = h.end, from = end - HISTORY_HOURS * 3600, span = end - from;
    const t = personTime(h.people, s.name, from, end);
    if (!t.rooms.length) return nothing;
    const c = thingColor(s.name), dup = (r) => t.rooms.some((x) => x !== r && x.room === r.room);
    const label = (r) => (dup(r) ? `${r.room} (${r.floor})` : r.room);
    // Past the top 6, and any under 20 minutes in all, rooms share one "Other" lane, when there are two or more; a tap on it
    // shows every room, and "Fewer" folds them again.
    const minor = t.rooms.filter((r, i) => i >= 6 || r.secs < 20 * 60), fold = minor.length > 1 && !this._allRooms;
    const rows = [...(fold ? t.rooms.filter((r) => !minor.includes(r)) : t.rooms).map((r) => ({ label: label(r), c, spans: r.spans, secs: r.secs })),
      ...(fold ? [{ label: "Other", title: minor.map(label).join(", "), c, spans: minor.flatMap((r) => r.spans).sort((x, y) => x[0] - y[0]), secs: minor.reduce((n, r) => n + r.secs, 0), open: () => this._showRooms(true) }] : [])];
    return html`<div class="day">${this._lanes(rows, from, span, now, h.away)}
      <div class="sum">${t.rooms.length} ${t.rooms.length === 1 ? "room" : "rooms"} · ${t.moves} ${t.moves === 1 ? "move" : "moves"} · longest ${laneTime(t.longest.secs)} in ${t.longest.room}${this._allRooms && minor.length > 1
        ? html` · <button class="fewer" aria-expanded="true" @click=${() => this._showRooms(false)}>Fewer</button>` : nothing}</div></div>`;
  }

  /** A room's or floor's sheet over its timeline: who is here now and since when, then its last 24 hours as lanes (each one's
   *  stays, and its modes) or as time here, a swipe apart. */
  _room(s, h, now) {
    const end = h.end, from = end - HISTORY_HOURS * 3600, span = end - from;
    // The charts follow the filter over the sheet; the card of who is here now does not.
    const pick = this._who, shown = !pick ? h.people : h.people.filter((p) => (pick === ":people" ? !p.pet : pick === ":pets" ? p.pet : p.name === pick));
    const modes = !pick || pick === ":modes" ? h.modes || [] : [];
    const room = s.kind === "room" ? s.room : null;   // a floor: any room on it
    const all = roomTime(h.people, room, s.floor, from, end), t = pick ? roomTime(shown, room, s.floor, from, end) : all;
    const inRoom = (x) => x.floor === s.floor && (room ? x.room === room : x.room && !["Outside", "unknown", "unavailable"].includes(x.room));
    // Who is here now from the live room sensors, so the card keeps up while the sheet stays open.
    const st = this.hass?.states || {};
    const here = h.people.filter((p) => st[p.floorEnt]?.state === s.floor && inRoom({ room: st[p.roomEnt]?.state, floor: s.floor }));
    if (!all.spells.length && !here.length) return nothing;
    const last = all.spells[all.spells.length - 1], mode = h.occ ? this.hass.states?.[h.occ]?.attributes?.mode || null   // live, so it follows the room while the sheet is open
      : (h.modes || []).find((m) => m.ongoing)?.mode || null;
    // Still in the spell the history ended in, or come in since; left since, it has been empty about that long.
    const ongoing = last && end - last[1] < 60;
    const since = here.length ? (ongoing ? last[0] : end) : ongoing ? end : last[1];
    const who = (p) => (p.pet ? p.name : firstName(p.name));
    const visits = room ? subjectHistory(shown, s, Infinity).length : t.visits;
    const clip = (a, b) => [Math.max(a, from), Math.min(b, end)];
    const modeSecs = {};
    for (const m of modes) { const [a, b] = clip(m.start, m.end); if (b > a) modeSecs[m.mode] = (modeSecs[m.mode] || 0) + b - a; }
    const amber = "var(--amber-color, #ffc107)";
    const lanes = [...t.each.map((e) => ({ label: who(e), c: thingColor(e.name),
        spans: (shown.find((p) => p.name === e.name)?.stays || []).filter(inRoom).map((x) => clip(x.start, x.end)),
        away: shown.find((p) => p.name === e.name)?.away || [] })),
      ...Object.keys(modeSecs).map((m) => ({ label: m, c: amber, spans: modes.filter((x) => x.mode === m).map((x) => clip(x.start, x.end)) }))];
    const toPerson = (name) => { const p = h.people.find((x) => x.name === name); return p ? () => this._toPerson(p) : null; };
    const bars = [...t.each.map((e) => ({ label: who(e), c: thingColor(e.name), secs: e.secs, open: toPerson(e.name) })),
      ...Object.entries(modeSecs).map(([m, secs]) => ({ label: m, c: amber, secs }))];
    const mins = (v) => (v > 0 && v < 0.5 ? "<1" : Math.round(v));   // a visible sliver is not "0 min"
    // The room's mode each hour, whatever the filter: it is the room's, against people's time in it (all of them, whatever the filter).
    const hourMode = hourModes(all.hours, h.modes, all.peopled);
    // The hour still running shows the mode the room is in now, however little of the hour it has had.
    if (h.occ && hourMode.length && Date.now() / 1000 < all.hours[all.hours.length - 1].t + 3600) hourMode[hourMode.length - 1] = mode;
    const hourTip = (x, i) => `${hourName(x.t)}${x === t.hours[t.hours.length - 1] ? " so far" : ""} · ${[x.people > 0 && `people ${mins(x.people)} min`, x.pets > 0 && `pets ${mins(x.pets)} min`].filter(Boolean).join(" · ") || "empty"}${hourMode[i] ? ` · ${hourMode[i]}` : ""}`;
    // One tab stop (the current hour); the arrow keys walk the hours.
    const hourKey = (e) => { const to = { ArrowLeft: e.target.previousElementSibling, ArrowRight: e.target.nextElementSibling }[e.key]; if (to) { e.preventDefault(); to.focus(); } };
    const busiest = t.hours.reduce((b, x) => (x.min > b.min ? x : b), { min: 0 });
    const pages = [
      ["Time here", html`${pick === ":modes" ? nothing : html`<div class="tiles"><div><b>${fmtAge(t.total)}</b><small>occupied</small></div><div><b>${visits}</b><small>visits</small></div>
          <div><b>${busiest.t ? hourName(busiest.t) : "—"}</b><small>busiest hour</small></div></div>
        <div class="lbl">Minutes occupied, by hour</div>
        <div class="hours" @keydown=${hourKey}>${t.hours.map((x, i) => html`<span tabindex=${i === t.hours.length - 1 ? 0 : -1} role="img" aria-label=${hourTip(x, i)} data-tip=${hourTip(x, i)}><i class=${x.min ? "on" : ""}
            style=${`height: ${(x.min / 60) * 100}%${x.min ? `; background: linear-gradient(to top, var(--sx-people) ${(x.people / x.min) * 100}%, var(--sx-pets) 0)` : ""}`}></i></span>`)}</div>
        ${hourMode.some(Boolean) ? html`<div class="hmodes" aria-hidden="true">${hourMode.map((m) => html`<span>${m ? html`<ha-icon icon=${modeIcon(m)}></ha-icon>` : nothing}</span>`)}</div>` : nothing}
        <div class="axis"><span>${t.hours.length ? hourName(t.hours[0].t) : ""}</span><span>now</span></div>
        <div class="hkey"><span><i style="background: var(--sx-people)"></i>People</span><span><i style="background: var(--sx-pets)"></i>Pets only</span></div>`}
        <div class="lbl">Time here</div>${this._bars(bars)}`],
      ["Last 24 hours", this._lanes(lanes, from, span, now)],
    ];
    // Four faces fit a narrow phone beside the text; more are a count.
    const faces = here.length > 4 ? [...here.slice(0, 3).map((p) => face(this.hass, p, () => this._toPerson(p))), html`<span class="face none">+${here.length - 3}</span>`]
      : here.map((p) => face(this.hass, p, () => this._toPerson(p)));
    return html`<div class="now rnow">
        <div class="faces">${here.length ? faces : html`<span class="face none"><ha-icon icon="mdi:door-open"></ha-icon></span>`}</div>
        <div><div class="place">${here.length ? "Occupied" : "Empty"} ${fmtAge(now - since)}</div>
          <div class="floorname">${here.length ? `${here.map(who).join(", ")} · ` : ""}since ${clockAt(since, now)}</div>
          <div class="facts">${mode ? html`<span class="fact" style=${`--c: ${amber}`}><ha-icon icon="mdi:tune-variant"></ha-icon>${mode}</span>` : nothing}
            <span class="fact" style="--c: var(--primary-color)"><ha-icon icon="mdi:account-group"></ha-icon>${all.each.length} here today</span></div></div>
      </div>
      ${this._pages(pages)}`;
  }

  /** A person's things, as their sheet lists them: with them, elsewhere (maybe on purpose), and not heard lately. */
  _things(s, h, d) {
    const layout = this._data?.layout || this.layout, owners = layout?.thing_owners || {}, states = this.hass?.states || {};
    // A pet's own tag has the pet's slug: it is the pet, not something with it.
    const mine = Object.entries(owners).filter(([slug, p]) => p === h.pid && !(s.pet && p === `person.${slug}`)).map(([slug]) => ({ slug, state: states[`sensor.${slug}_sextant_location`] }));
    if (!mine.length) return nothing;
    const g = thingGroups(mine, d?.outside ? null : d?.room, d?.floor), first = firstName(s.name);
    const name = (t) => ownName(thingName(this._data, t.slug), s.name);
    const icon = (t) => classIcon(layout?.thing_classes?.[t.slug]) || "mdi:tag-outline";
    const place = (t) => (t.spot ? `${t.room} · ${spotInRoom(t.spot, t.room)}` : t.room);
    const now = Date.now() / 1000;
    return html`
      ${g.with.length ? html`<div class="withbox"><div class="lbl">With ${first} · ${d.room}</div><div class="facts">${g.with.map((t) => html`<span class="fact"
          title=${place(t)}><ha-icon icon=${icon(t)}></ha-icon>${name(t)}</span>`)}</div></div>` : nothing}
      ${g.elsewhere.length ? html`<div class="lbl">Elsewhere · ${g.elsewhere.length}</div>${g.elsewhere.map((t) => html`<div class="thing">
          <ha-icon icon=${icon(t)}></ha-icon><span class="n">${name(t)}<small>${place(t)}</small></span>
          ${t.since ? html`<span class="d">since ${clockAt(t.since, now)}</span>` : nothing}</div>`)}` : nothing}
      ${g.quiet.length ? html`<div class="lbl warn">Not heard lately · ${g.quiet.length}</div>${g.quiet.map((t) => html`<div class="thing quiet">
          <ha-icon icon=${icon(t)}></ha-icon><span class="n">${name(t)}<small>${t.room ? `last in ${place(t)}` : "not placed"}</small></span>
          ${t.heardAt ? html`<span class="d">${fmtAge(now - t.heardAt)}</span>` : nothing}</div>`)}` : nothing}`;
  }

  render() {
    const s = this._subject, h = this._hist, now = Date.now() / 1000;
    if (!s) return nothing;
    const title = s.kind === "person" ? s.label : s.kind === "room" ? s.room : s.floor;
    // A room's or floor's timeline leaves out short visits (and short modes), and a room's shows its empty spells.
    const place = s.kind !== "person", all = h?.people ? [...subjectHistory(h.people, s, Infinity), ...(h.modes || [])] : [];
    // The filter: everyone, a group (":people", ":pets", ":modes", which no name can be) or one name.
    const who = this._who, group = (r) => (r.mode ? ":modes" : r.pet ? ":pets" : ":people");
    const picked = who ? all.filter((r) => (who[0] === ":" ? group(r) === who : !r.mode && r.name === who)) : all;
    let kept = place ? picked.filter((r) => r.ongoing || r.end - r.start >= SHORT_VISIT_SECS) : picked;
    const hidden = picked.length - kept.length;
    // Empty of everyone, or of the people or the pets shown; short visits still break an empty spell.
    if (place && h?.people && (!who || who === ":people" || who === ":pets")) kept = [...kept, ...emptySpells(picked.filter((r) => !r.mode), h.end)];
    // Joined before the limit, so a long run of one move counts every visit.
    const rows = joinRepeats(kept.sort((a, b) => b.start - a.start)).slice(0, 100);
    const floors = new Set(rows.map((r) => r.floor).filter(Boolean));
    // "Michelle Great Room → Master Bedroom": the name only when the sheet is not one person's.
    const what = (r) => r.empty ? html`<span class="to">${who === ":people" ? "No people" : who === ":pets" ? "No pets" : "Empty"}</span>` : s.kind === "room" ? (r.mode ? html`<span class="to">${r.mode}</span> on${r.count > 1
      ? html` <small>· ${r.count} times since ${clockAt(r.first, now)}</small>` : nothing}` : html`<b>${r.pet ? r.name : firstName(r.name)}</b> ${r.count > 1
      ? html`in and out <small>· ${r.count} times since ${clockAt(r.first, now)}</small>` : r.from ? html`in <span class="from">from ${r.from}</span>` : "in"}`)
      : r.mode ? html`<span class="from">${r.room} →</span> <span class="to">${r.mode}</span>${r.count > 1
      ? html` <small>· ${r.count} times since ${clockAt(r.first, now)}</small>` : nothing}` : html`${s.kind === "person" ? nothing : html`<b>${r.pet ? r.name : firstName(r.name)}</b> `}${r.from
      ? html`<span class="from">${r.from} →</span> ` : nothing}<span class="to">${r.room || "Not placed"}</span>${s.kind === "person" && floors.size > 1 && r.floor ? html` <small>· ${r.floor}</small>` : nothing}${r.count > 1
      ? html` <small>· ${r.count} times since ${clockAt(r.first, now)}</small>` : nothing}`;
    let body, filters = nothing;
    if (!h) body = html`<div class="hint">Loading…</div>`;
    else if (h.error) body = html`<div class="hint">History is not available (${h.error}). It comes from Home Assistant's recorder, so the people's and pets' room and floor sensors need to be recorded.</div>`;
    else if (h.untracked) body = html`<div class="hint">Sextant keeps no room history for ${title}: only people and pets with a person entity have one.</div>`;
    else if (!all.length) body = html`<div class="hint">${s.kind === "person" ? "No history" : "Nobody"} in the last ${HISTORY_HOURS} hours.</div>`;
    else {
      const ev = (r) => {
        const cur = r.ongoing;
        // Each one's dot in the colour the map gives their name, so a room's list shows who is who at a glance.
        return html`<li class="ev ${cur ? "cur" : ""} ${r.room || r.mode ? "" : "nowhere"}" style=${`--who: ${r.mode ? "var(--amber-color, #ffc107)" : r.empty ? "var(--divider-color, #888)" : thingColor(r.name)}`}>
          <span class="t">${clockAt(r.start, now)}</span>
          <span class="what">${what(r)}</span>
          <span class="d" title=${r.count > 1 ? "Time there in all" : ""}>${cur ? `now · ${fmtAge(now - r.start)}` : fmtAge(r.total)}</span></li>`;
      };
      // A room's or floor's rows under "Tonight", "This afternoon" and so on.
      const groups = [];
      for (const r of rows) {
        const k = place ? partOfDay(r.start, now) : "";
        if (groups[groups.length - 1]?.k !== k) groups.push({ k, rows: [] });
        groups[groups.length - 1].rows.push(r);
      }
      const pets = all.some((r) => !r.mode && r.pet), people = all.some((r) => !r.mode && !r.pet);
      // Everyone, People, Pets: no one name and no modes (each hour's mode shows under the chart).
      const kinds = place && pets && people ? [[null, "Everyone"], [":people", "People"], [":pets", "Pets"]] : [];
      filters = kinds.length ? html`<div class="who" role="group" aria-label="Show">${kinds.map(([v, l]) => html`<button class=${this._who === v ? "on" : ""}
          aria-pressed=${this._who === v ? "true" : "false"} @click=${() => { this._who = v; }}>${l}</button>`)}</div>` : nothing;
      body = html`${groups.map((g) => html`${g.k ? html`<div class="lbl">${g.k}</div>` : nothing}<ol class="tl">${g.rows.map(ev)}</ol>`)}
        ${rows.length ? nothing : html`<div class="hint">Nothing to show.</div>`}
        ${hidden ? html`<div class="hint">${hidden} short ${who === ":modes" ? (hidden === 1 ? "mode" : "modes") : hidden === 1 ? "visit" : "visits"} under ${SHORT_VISIT_SECS / 60} minutes not shown.</div>` : nothing}`;
    }
    const d = s.kind === "person" ? chipDetail(this.hass?.states, s.name, s.ids, this.layout?.thing_classes) : null;
    this._view = s.kind === "person" ? this._mapView(s, d) : null;
    return html`<dialog class="sheet" aria-label=${`${title}: history`}
        @cancel=${(e) => { e.preventDefault(); this.close(); }}
        @click=${(e) => { if (e.target === e.currentTarget) this.close(); }}>
        <div class="sh"><div><b>${title}</b><small>${s.kind === "room" ? `${s.floor} · ` : ""}last ${HISTORY_HOURS} hours</small></div>
          <button class="iconbtn close" title="Close" aria-label="Close" @click=${() => this.close()}><ha-icon icon="mdi:close"></ha-icon></button></div>
        <div class="sb">
          ${s.kind === "person" ? html`<div class="now">${details(this.hass, d && s.picture ? { ...d, picture: s.picture } : d, s.pet, true, null, null,
            (room, floor) => this._toRoom(room, floor), s.name)}</div>${this._mapBlock(s, this._view)}${this._awayMapBlock(d?.mapEntity)}` : nothing}
          ${s.kind === "person" && h?.people ? this._person(s, h, now) : nothing}
          ${s.kind === "person" && h?.pid ? this._things(s, h, d) : nothing}
          ${filters}
          ${place && h?.people ? this._room(s, h, now) : nothing}
          ${body}
        </div>
      </dialog>`;
  }
}
if (!customElements.get("sextant-history")) customElements.define("sextant-history", SextantHistory);
