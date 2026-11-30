/** Occupancy tab: floors stacked like the house, a row per room with who is in it and why it is on,
 *  the empty rooms on one line. Tapping a person, pet, room or floor opens its last 24 hours. Read only. */
import { LitElement, html, css, nothing, repeat } from "./lit.js";
import { sharedStyles, classIcon } from "./sextant-ui.js";
import { occupancyByFloor, isActive, outsideNow, chipDetail, firstName, spotInRoom, SOURCE_ICON, SOURCE_LABEL, modeIcon, clockAt } from "./sextant-occupancy-data.js";
import { HISTORY_HOURS, detailStyles, details } from "./sextant-history.js";

class SextantOccupancy extends LitElement {
  static properties = { hass: {}, data: {}, _hover: { state: true } };

  constructor() {
    super();
    this._hover = null;         // "<floor>|<room>|<name>" of the chip whose details show on mouse hover
    // On the document: the hover popup has no focus inside this element for Escape to reach.
    this._onKey = (e) => { if (e.key === "Escape") this._hover = null; };   // the sheet closes itself on Escape
  }

  connectedCallback() { super.connectedCallback(); document.addEventListener("keydown", this._onKey); }
  disconnectedCallback() { super.disconnectedCallback(); document.removeEventListener("keydown", this._onKey); }

  willUpdate() {
    this._floors = occupancyByFloor(this.hass?.states, this.data?.layout?.floor);
    const out = outsideNow(this.hass?.states);
    this._outside = out.people.length || out.pets.length
      ? { name: "Outside", outside: true, people: out.people.length, pets: out.pets.length, rooms: [{ room: "Outside", floor: "", on: true, peopleOn: out.people.length > 0, ids: {}, sources: [], ...out }] }
      : null;
  }

  static styles = [sharedStyles, detailStyles, css`
    :host { display: block; overflow-y: auto; padding: 16px; max-width: 900px; margin: 0 auto; }
    .floor { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 12px; padding: 10px 14px; margin-bottom: 12px; }
    .fh { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
    .fh .fname { flex: 1; font-size: 15px; font-weight: 600; text-align: start; }
    .pill { font-size: 12px; padding: 2px 10px; border-radius: 8px; background: var(--secondary-background-color); color: var(--secondary-text-color); white-space: nowrap; }
    .pill.on { background: color-mix(in srgb, var(--success-color, #4caf50) 20%, transparent); color: var(--primary-text-color); }
    /* A name that opens its history: reads as text, works as a button. */
    button.link { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; text-align: start; }
    button.link:hover { text-decoration: underline; }
    button.link:focus-visible, button.chip:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 4px; }

    /* A row per room. Narrow: the name and icons on one line, the chips under them. */
    .row { display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "n i" "w w"; gap: 4px 8px; padding: 8px 4px; border-top: 1px solid var(--divider-color); }
    .fh + .row { border-top: 0; }
    .row.tap { cursor: pointer; }
    /* The left edge says why: solid occupied, faint pets only, orange a mode (which also tints the row). */
    .row.on { box-shadow: inset 3px 0 0 var(--primary-color); padding-left: 10px; }
    .row.pets { box-shadow: inset 3px 0 0 color-mix(in srgb, var(--primary-color) 45%, transparent); padding-left: 10px; }
    .row.mode { box-shadow: inset 3px 0 0 var(--accent-color, #ff9800); padding-left: 10px; background: color-mix(in srgb, var(--accent-color, #ff9800) 8%, transparent); }
    .rn { grid-area: n; font-size: 13px; font-weight: 500; min-width: 0; overflow-wrap: anywhere; }
    .rn .ml { color: var(--accent-color, #ff9800); font-weight: 400; font-size: 12px; margin-left: 6px; }
    .src { grid-area: i; display: flex; align-items: center; gap: 4px; color: var(--secondary-text-color); }
    .src ha-icon { --mdc-icon-size: 16px; }
    .src .mi { --mdc-icon-size: 18px; color: var(--accent-color, #ff9800); }
    .w { grid-area: w; display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
    .since { display: none; }
    /* Wide: one line per room, with when it last turned on or off. */
    @media (min-width: 601px) {
      .row { grid-template-columns: 190px minmax(0, 1fr) auto auto; grid-template-areas: "n w t i"; align-items: center; }
      .since { display: block; grid-area: t; font-size: 12px; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    }
    .quiet { font-size: 12px; color: var(--secondary-text-color); padding: 8px 4px 2px; border-top: 1px solid var(--divider-color); }
    .fh + .quiet { border-top: 0; }

    .chip { display: inline-flex; align-items: center; gap: 3px; font-size: 12px; padding: 2px 7px; border-radius: 10px; background: var(--card-background-color); border: 1px solid var(--divider-color); }
    .chip ha-icon { --mdc-icon-size: 14px; }
    .foot { font-size: 12px; color: var(--secondary-text-color); }
    .who { position: relative; display: inline-block; max-width: 100%; }
    button.chip { font: inherit; font-size: 12px; color: var(--primary-text-color); cursor: pointer; text-align: start; max-width: 100%; white-space: nowrap; }
    @media (pointer: coarse) { button.chip { min-height: 32px; padding: 4px 10px; } }
    button.chip.locked ha-icon { color: var(--secondary-text-color); }
    /* One line: a long spot ends in an ellipsis (the details have it whole). */
    .chip .spot { color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; min-width: 0; }
    .pop { position: absolute; z-index: 5; top: calc(100% + 4px); left: 0; width: max-content; min-width: 180px; max-width: min(300px, 80vw); padding: 10px 12px; border-radius: 10px;
      background: var(--card-background-color); color: var(--primary-text-color); border: 1px solid var(--divider-color);
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25); pointer-events: none; }
    .hint.more { margin-top: 8px; padding-top: 6px; border-top: 1px solid var(--divider-color); }
  `];

  /** A chip: hovering with a mouse shows its details; a tap or click opens the person's or pet's history. */
  _chip(r, name, icon, label = name) {
    const d = chipDetail(this.hass?.states, name, r.ids, this.data?.layout?.thing_classes);
    // A person's chip shows what is tracking them (phone, watch) when that thing has a class.
    const pet = icon === "mdi:paw";   // before a person's icon becomes their device's
    if (icon === "mdi:account" && d?.thingClass) icon = classIcon(d.thingClass) || icon;
    const key = `${r.floor}|${r.room}|${name}`;
    const spot = d?.spot && d.room === r.room ? spotInRoom(d.spot, r.room, name) : null;
    return html`<span class="who"
        @pointerenter=${(e) => { if (e.pointerType === "mouse") this._hover = key; }}
        @pointerleave=${() => { if (this._hover === key) this._hover = null; }}>
      <button class=${d?.locked ? "chip locked" : "chip"} aria-label=${`${label}${d?.locked ? " (phone locked)" : ""}: details and history`}
          @click=${(e) => { this._hover = null; this._openHistory(e, { kind: "person", name, label, pet, ids: r.ids }); }}>
        <ha-icon icon=${icon}></ha-icon>${label}${spot ? html`<span class="spot">&nbsp;· ${spot}</span>` : nothing}</button>
      ${this._hover === key ? html`<div class="pop" role="tooltip">${details(this.hass, d, pet, false, name, icon)}<div class="hint more">Click for the last ${HISTORY_HOURS} hours</div></div>` : nothing}
    </span>`;
  }


  _openHistory(e, subject) { this.renderRoot.querySelector("sextant-history")?.open(subject, e.currentTarget); }

  _room(f, r) {
    const icons = r.on ? r.sources : [];
    // A click anywhere on the row opens the room's sheet, as its name does; the chips open their own.
    const tap = f.outside ? null : (e) => {
      if (!e.target.closest("button")) this._openHistory({ currentTarget: e.currentTarget.querySelector(".rn button") }, { kind: "room", room: r.room, floor: r.floor });
    };
    return html`<div class="row ${r.on ? (r.peopleOn ? "on" : "pets") : ""} ${r.mode ? "mode" : ""} ${tap ? "tap" : ""}" @click=${tap}>
      <div class="rn">${f.outside ? "Outside" : this._roomLink(r)}${r.mode ? html`<span class="ml">${r.mode}</span>` : nothing}</div>
      <div class="w">
        ${r.people.map((p) => this._chip(r, p, "mdi:account", firstName(p)))}
        ${r.pets.map((p) => this._chip(r, p, "mdi:paw"))}
      </div>
      <span class="since" title="When the room last turned on or off">${r.since ? clockAt(r.since) : ""}</span>
      <div class="src">${icons.map((x) => html`<ha-icon icon=${SOURCE_ICON[x] || "mdi:help-circle-outline"} title=${SOURCE_LABEL[x] || x}></ha-icon>`)}${r.mode ? html`<ha-icon class="mi" icon=${modeIcon(r.mode)} title=${r.mode}></ha-icon>` : nothing}</div>
    </div>`;
  }

  _roomLink(r) {
    return html`<button class="link" aria-label=${`${r.room}: history`} @click=${(e) => this._openHistory(e, { kind: "room", room: r.room, floor: r.floor })}>${r.room}</button>`;
  }

  render() {
    const floors = this._floors || [];
    if (!floors.length && !this._outside) return html`<div class="empty">No room sensors yet. Draw rooms in Edit.</div>`;
    const people = new Set(floors.flatMap((f) => f.rooms.flatMap((r) => r.people))).size;
    return html`${[...floors, ...(this._outside ? [this._outside] : [])].map((f) => {
      const active = f.rooms.filter(isActive), quiet = f.rooms.filter((r) => !isActive(r));
      return html`<div class="floor">
        <div class="fh">${f.outside ? html`<span class="fname">${f.name}</span>`
          : html`<button class="link fname" aria-label=${`${f.name}: history`} @click=${(e) => this._openHistory(e, { kind: "floor", floor: f.name })}>${f.name}</button>`}
          <span class="pill ${f.people ? "on" : ""}">${f.people} ${f.people === 1 ? "person" : "people"}</span>
          ${f.pets ? html`<span class="pill">${f.pets} ${f.pets === 1 ? "pet" : "pets"}</span>` : nothing}</div>
        ${repeat(active, (r) => r.room, (r) => this._room(f, r))}
        ${quiet.length ? html`<div class="quiet">${active.length ? "Empty" : "Nobody"}: ${quiet.map((r, i) => html`${i ? ", " : ""}${this._roomLink(r)}`)}</div>` : nothing}
      </div>`;
    })}
      <div class="foot">${people} ${people === 1 ? "person" : "people"} in the house</div>
      <sextant-history .hass=${this.hass} .layout=${this.data?.layout}></sextant-history>`;
  }
}
if (!customElements.get("sextant-occupancy")) customElements.define("sextant-occupancy", SextantOccupancy);
