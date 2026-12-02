/**
 * Sextant cat leaderboard for Lovelace: who moved most, from sensor.sextant_cat_activity.
 *
 *   type: custom:sextant-cat-board
 *   style: podium        # podium: the top three on steps, the rest under them; meter: a level meter per cat
 *   span: day            # day (last 24 hours) or week (last 7 days)
 *   entity: sensor.sextant_cat_activity   # optional
 *
 * Resource: /sextant/v/<version>/sextant-cat-board.js (module); see docs/recipes.md.
 * A cat's photo is its person.<slug>'s picture; a cat with no points sleeps.
 */
import { LitElement, html, css, nothing } from "./lit.js";
import { catBoard } from "./sextant-where.js";
import { askStrimmer } from "./sextant-occupancy-data.js";

const STYLES = ["podium", "meter"];
const SPANS = ["day", "week"];
const SEGMENTS = 10;

class SextantCatBoard extends LitElement {
  static properties = { hass: { attribute: false }, _config: { state: true } };

  static getStubConfig() { return { style: "podium", span: "day" }; }

  setConfig(config) {
    if (config?.style != null && !STYLES.includes(config.style)) throw new Error(`style: one of ${STYLES.join(", ")}`);
    if (config?.span != null && !SPANS.includes(config.span)) throw new Error(`span: one of ${SPANS.join(", ")}`);
    this._config = { style: "podium", span: "day", entity: "sensor.sextant_cat_activity", ...config };
  }

  getCardSize() { return 4; }

  // Only the board's sensor changes what is drawn (pictures barely change).
  shouldUpdate(changed) {
    if (!changed.has("hass") || changed.size > 1) return true;
    const e = this._config?.entity;
    return changed.get("hass")?.states?.[e] !== this.hass?.states?.[e];
  }

  updated(changed) { if (changed.has("hass")) askStrimmer(this.hass?.connection); }

  _more() { this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: this._config.entity }, bubbles: true, composed: true })); }

  _face(r, cls = "") {
    return html`<span class="face ${cls}">${r.picture ? html`<img src=${r.picture} alt="">` : html`<ha-icon icon="mdi:cat"></ha-icon>`}
      ${r.points ? nothing : html`<span class="zz"><ha-icon icon="mdi:sleep"></ha-icon></span>`}</span>`;
  }

  _podium(rows) {
    const top = rows.slice(0, 3), rest = rows.slice(3);
    const order = [1, 0, 2].filter((i) => top[i]);   // second, first, third
    return html`<div class="podium">${order.map((i) => html`<div class="place p${i + 1}">
        ${i === 0 && top[0].points ? html`<ha-icon class="crown" icon="mdi:crown"></ha-icon>` : nothing}
        ${this._face(top[i], i === 0 ? "big" : "")}
        <div class="nm">${top[i].name}</div><div class="pts">${top[i].points}</div>
        <div class="step">${i + 1}</div></div>`)}</div>
      ${rest.length ? html`<div class="rest">${rest.map((r) => html`<span class="chip">${this._face(r, "sm")}${r.name}
        <b>${r.points || nothing}</b></span>`)}</div>` : nothing}`;
  }

  _meter(rows) {
    const max = Math.max(0, ...rows.map((r) => r.points));
    return html`<div class="meter">${rows.map((r) => {
      const lit = max ? Math.round(r.points / max * SEGMENTS) : 0;
      return html`<div class="col"><div class="pts">${r.points}</div>
        <div class="bars">${Array.from({ length: SEGMENTS }, (_, j) => html`<span class=${j < lit ? (j >= 7 ? "hot" : j >= 4 ? "warm" : "on") : ""}></span>`)}</div>
        ${this._face(r, "sm")}<div class="nm">${r.name}</div></div>`;
    })}</div>`;
  }

  render() {
    if (!this._config || !this.hass) return nothing;
    const rows = catBoard(this.hass.states, this._config.entity, this._config.span);
    const title = this._config.title ?? (this._config.span === "week" ? "Last 7 days" : "Last 24 hours");
    return html`<ha-card @click=${this._more}>
      ${title ? html`<div class="title">${title}</div>` : nothing}
      ${!rows.length ? html`<div class="empty">No cats have moved yet</div>` : this._config.style === "meter" ? this._meter(rows) : this._podium(rows)}
    </ha-card>`;
  }

  static styles = css`
    ha-card { padding: 12px 16px 16px; cursor: pointer; }
    .title { font-size: 14px; color: var(--secondary-text-color); margin-bottom: 8px; }
    .empty { color: var(--secondary-text-color); text-align: center; padding: 16px 0; }
    .face { position: relative; display: inline-grid; place-items: center; width: 48px; height: 48px; border-radius: 50%;
      background: var(--secondary-background-color); --mdc-icon-size: 26px; color: var(--secondary-text-color); flex: none; }
    .face img { width: 100%; height: 100%; border-radius: 50%; object-fit: cover; }
    .face.big { width: 64px; height: 64px; }
    .face.sm { width: 30px; height: 30px; --mdc-icon-size: 18px; }
    .zz { position: absolute; right: -4px; top: -4px; width: 18px; height: 18px; border-radius: 50%; display: grid; place-items: center;
      background: var(--blue-color, #2196f3); color: #fff; --mdc-icon-size: 12px; border: 2px solid var(--card-background-color, var(--ha-card-background)); }
    .face.sm .zz { width: 14px; height: 14px; --mdc-icon-size: 10px; }
    .podium { display: flex; justify-content: center; align-items: flex-end; gap: 8px; }
    .place { display: flex; flex-direction: column; align-items: center; width: 31%; max-width: 120px; }
    .crown { color: var(--amber-color, #ffc107); --mdc-icon-size: 28px; margin-bottom: -4px; }
    .nm { font-size: 13px; margin-top: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
    .pts { font-size: 12px; color: var(--secondary-text-color); }
    .step { width: 100%; margin-top: 6px; border-radius: 8px 8px 0 0; display: grid; place-items: center; font-size: 20px; font-weight: 500;
      color: var(--secondary-text-color); background: var(--secondary-background-color); }
    .p1 .step { height: 64px; background: color-mix(in srgb, var(--amber-color, #ffc107) 30%, var(--secondary-background-color)); }
    .p2 .step { height: 44px; background: color-mix(in srgb, #b0bec5 35%, var(--secondary-background-color)); }
    .p3 .step { height: 30px; background: color-mix(in srgb, #bf8a5a 35%, var(--secondary-background-color)); }
    .rest { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px; margin-top: 12px; }
    .chip { display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px 2px 2px; border-radius: 999px; font-size: 13px;
      background: var(--secondary-background-color); }
    .chip b { font-weight: 500; color: var(--secondary-text-color); }
    .meter { display: flex; gap: 8px; align-items: flex-end; }
    .col { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 4px; }
    .bars { display: flex; flex-direction: column-reverse; gap: 3px; width: 100%; max-width: 40px; }
    .bars span { height: 9px; border-radius: 2px; background: var(--secondary-background-color); }
    .bars .on { background: var(--green-color, #4caf50); }
    .bars .warm { background: var(--amber-color, #ffc107); }
    .bars .hot { background: var(--red-color, #f44336); }
  `;
}

if (!customElements.get("sextant-cat-board")) customElements.define("sextant-cat-board", SextantCatBoard);

window.customCards = window.customCards || [];
window.customCards.push({ type: "sextant-cat-board", name: "Sextant Cat Board", description: "Which cat moved most, on a podium or as zoomie meters.", preview: true, documentationURL: "https://github.com/davidcoulson/sextant" });
