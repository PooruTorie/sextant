/** The history sheet: a person's, pet's, room's or floor's last 24 hours as a timeline, up from the bottom
 *  on a phone, a panel on the right when wide. The Occupancy tab and the Where card open it. Read only. */
import { LitElement, html, css, nothing } from "./lit.js";
import { sharedStyles, fmtAge, fmtLen, classIcon, THING_CLASSES } from "./sextant-ui.js";
import { chipDetail, WHERE_SOURCE, WHERE_ICON, trackedPeople, staysFromHistory, subjectHistory, joinRepeats, modeStays, modeEntityOf,
  clockAt, confidenceLevel, firstName } from "./sextant-occupancy-data.js";
import { thingColor } from "./sextant-map.js";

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
 *  (the history sheet, where a phone has no hover). ``name`` heads it in the popup; the sheet's own title names them. */
export function details(hass, d, pet = false, full = false, name = null, icon = null) {
  if (!d) return head(hass, pet, name, icon, html`<div class="hint">No Sextant location sensor found.</div>`, null, full);

  const room = d.outside ? "Outside" : d.room && d.room !== "unknown" ? d.room : "Somewhere unknown";
  const floor = !d.outside && d.floor && d.floor !== "unknown" ? d.floor : null;
  // A pet is its own tag: "Tracked by Cat" says nothing.
  const device = pet ? null : d.thing ? (THING_CLASSES.find(([k]) => k && k === d.thingClass) || [])[1] || d.thing : d.tracker;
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
        <div class="place">${room}${d.spot && !d.outside ? html`<span class="muted"> · ${d.spot}${d.spotSince ? ` (${fmtAge((Date.now() - d.spotSince) / 1000)})` : ""}</span>` : nothing}</div>
        ${floor ? html`<div class="floorname">${floor}</div>` : nothing}`;
  const facts = html`<div class="facts">
      ${fact("mdi:clock-outline", d.since ? fmtAge((Date.now() - d.since) / 1000) : null, "var(--blue-color, #2196f3)", d.outside ? "Out for" : "Here for")}
      ${fact(WHERE_ICON[d.source] || "mdi:help-circle-outline", heard, "var(--purple-color, #926bc7)", `${heard} · ${src}`)}
      ${level ? fact(level.icon, level.word, level.colour, why) : nothing}
      ${fact(pet ? "mdi:paw" : classIcon(d.thingClass) || "mdi:cellphone", device && d.locked ? `${device} (locked)` : device, "var(--secondary-text-color)", `Tracked by ${device}${d.locked ? " (locked)" : ""}`)}
    </div>`;
  const hIcon = icon || classIcon(d.thingClass);
  // The sheet: the facts beside the face, the confidence line under both; the hover popup is narrow, so facts under it.
  return full ? html`${head(hass, pet, name, hIcon, html`${place}${facts}`, d.picture, true)}${why ? html`<div class="why">${why}</div>` : nothing}`
    : html`${head(hass, pet, name, hIcon, place, d.picture)}${facts}`;
}

class SextantHistory extends LitElement {
  static properties = { hass: { attribute: false }, layout: { attribute: false }, _subject: { state: true }, _hist: { state: true } };

  constructor() {
    super();
    this._subject = null;       // what the sheet is for: {kind: "person"|"room"|"floor", ...}
    this._hist = null;          // {people: [{name, pet, stays}], modes} | {error} | {untracked} | null while loading
  }

  /** Opens the sheet for ``subject``; ``opener`` gets the focus back when it closes. */
  async open(subject, opener = null) {
    this._opener = opener;
    this._subject = subject;
    this._hist = null;
    const token = (this._token = {});
    const all = trackedPeople(this.hass?.states);
    const people = subject.kind === "person" ? all.filter((p) => p.name === subject.name) : all;
    // A pet known only by its tag has no room sensors of its own, so no history to read.
    if (subject.kind === "person" && !people.length) { this._hist = { untracked: true }; return; }
    // A room's or floor's sheet also shows its rooms' modes ("Eilee's Room → Sleep"), from each mode entity.
    const modes = subject.kind === "person" ? [] : (this.layout?.floor || []).flatMap((f) => (f.zones || []).map((z) => {
      const ent = modeEntityOf(z.mode_entity), label = typeof z.mode_label === "string" ? z.mode_label.trim().slice(0, 40) || null : null;
      return ent && z.entity_id && (subject.kind === "floor" ? f.name === subject.floor : f.name === subject.floor && z.entity_id === subject.room)
        ? { room: z.entity_id, floor: f.name, ent, label, option: /^(input_)?select\./.test(ent) } : null;
    })).filter(Boolean);
    const now = Date.now() / 1000;
    try {
      // Home Assistant's recorder keeps every state of the room and floor sensors, and any user may read it.
      const ids = [...people.flatMap((p) => [p.room, p.floor]), ...modes.map((m) => m.ent)];
      const r = ids.length ? await this.hass.callWS({
        type: "history/history_during_period", start_time: new Date((now - HISTORY_HOURS * 3600) * 1000).toISOString(),
        entity_ids: [...new Set(ids)], minimal_response: true, no_attributes: true, significant_changes_only: false,
      }) : {};
      if (token !== this._token) return;
      const end = Date.now() / 1000;
      this._hist = { people: people.map((p) => ({ name: p.name, pet: p.pet, stays: staysFromHistory(r?.[p.room], r?.[p.floor], end) })),
        modes: modes.flatMap((m) => modeStays(r?.[m.ent], m.label, m.option, end).map((s) => ({ ...s, room: m.room, floor: m.floor }))) };
    } catch (e) {
      if (token === this._token) this._hist = { error: e?.message || String(e) };
    }
  }

  close() {
    this.shadowRoot?.querySelector("dialog.sheet")?.close();   // while modal, the page behind it takes no focus
    this._subject = null; this._hist = null; this._token = null;
    if (this._opener?.isConnected) this._opener.focus();   // gone when its row changed while the sheet was open
  }

  updated(changed) {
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
  `];

  render() {
    const s = this._subject, h = this._hist, now = Date.now() / 1000;
    if (!s) return nothing;
    const title = s.kind === "person" ? s.label : s.kind === "room" ? s.room : s.floor;
    // Joined before the limit, so a long run of one move counts every visit.
    const rows = h?.people ? joinRepeats([...subjectHistory(h.people, s, Infinity), ...(h.modes || [])].sort((a, b) => b.start - a.start)).slice(0, 100) : [];
    const floors = new Set(rows.map((r) => r.floor).filter(Boolean));
    // "Michelle Great Room → Master Bedroom": the name only when the sheet is not one person's.
    const what = (r) => r.mode ? html`<span class="from">${r.room} →</span> <span class="to">${r.mode}</span>${r.count > 1
      ? html` <small>· ${r.count} times since ${clockAt(r.first, now)}</small>` : nothing}` : html`${s.kind === "person" ? nothing : html`<b>${r.pet ? r.name : firstName(r.name)}</b> `}${r.from
      ? html`<span class="from">${r.from} →</span> ` : nothing}<span class="to">${r.room || "Not placed"}</span>${s.kind === "person" && floors.size > 1 && r.floor ? html` <small>· ${r.floor}</small>` : nothing}${r.count > 1
      ? html` <small>· ${r.count} times since ${clockAt(r.first, now)}</small>` : nothing}`;
    let body;
    if (!h) body = html`<div class="hint">Loading…</div>`;
    else if (h.error) body = html`<div class="hint">History is not available (${h.error}). It comes from Home Assistant's recorder, so the people's and pets' room and floor sensors need to be recorded.</div>`;
    else if (h.untracked) body = html`<div class="hint">Sextant keeps no room history for ${title}: only people and pets with a person entity have one.</div>`;
    else if (!rows.length) body = html`<div class="hint">${s.kind === "person" ? "No history" : "Nobody"} in the last ${HISTORY_HOURS} hours.</div>`;
    else body = html`<ol class="tl">${rows.map((r) => {
      const cur = r.ongoing;
      // Each one's dot in the colour the map gives their name, so a room's list shows who is who at a glance.
      return html`<li class="ev ${cur ? "cur" : ""} ${r.room ? "" : "nowhere"}" style=${`--who: ${r.mode ? "var(--amber-color, #ffc107)" : thingColor(r.name)}`}>
        <span class="t">${clockAt(r.start, now)}</span>
        <span class="what">${what(r)}</span>
        <span class="d" title=${r.count > 1 ? "Time there in all" : ""}>${cur ? `now · ${fmtAge(now - r.start)}` : fmtAge(r.total)}</span></li>`;
    })}</ol>`;
    const d = s.kind === "person" ? chipDetail(this.hass?.states, s.name, s.ids, this.layout?.thing_classes) : null;
    return html`<dialog class="sheet" aria-label=${`${title}: history`}
        @cancel=${(e) => { e.preventDefault(); this.close(); }}
        @click=${(e) => { if (e.target === e.currentTarget) this.close(); }}>
        <div class="sh"><div><b>${title}</b><small>${s.kind === "room" ? `${s.floor} · ` : ""}last ${HISTORY_HOURS} hours</small></div>
          <button class="iconbtn close" title="Close" aria-label="Close" @click=${() => this.close()}><ha-icon icon="mdi:close"></ha-icon></button></div>
        <div class="sb">
          ${s.kind === "person" ? html`<div class="now">${details(this.hass, d && s.picture ? { ...d, picture: s.picture } : d, s.pet, true)}</div>` : nothing}
          ${body}
        </div>
      </dialog>`;
  }
}
if (!customElements.get("sextant-history")) customElements.define("sextant-history", SextantHistory);
