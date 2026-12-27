// A robot vacuum in Live (sextant-addons.js): the "Placed from" row in its details, and marking its dock.
import { builtin } from "./sextant-addons.js";
import { fmtNum } from "./sextant-ui.js";

builtin("liveDetails", {
  id: "robot",
  applies: (thing) => !!thing.robot,
  rows: ({ lit: { html }, ui, thing, hass }) => [{ label: "Placed from",
    value: html`its own map <span class="muted small">(${hass?.states?.[thing.robot]?.state || thing.robot_state || "unknown"}; the map fits this floor to ${ui.fmtLen(thing.rms_m, hass)})</span>` }],
});

builtin("ownPlaces", {
  id: "robot",
  applies: (thing) => !!thing.robot,
  words: ({ name, floor }) => ({
    icon: "mdi:home-import-outline",
    label: "Dock",
    tip: `Tap where ${name}'s dock is`,
    prompt: `Tap where ${name}'s dock is on the ${floor} plan (the robot need not be on it).`,
    title: `Mark the dock: tap where ${name}'s dock is. It is the most trusted point when its map is lined up with this floor`,
    marking: `Marking ${name}'s dock - tap the plan`,
    where: `Where is ${name}'s dock?`,
    ring: "the dock",
    place: `Mark ${name}'s dock here`,
  }),
  mark: async ({ thing, floor, x, y, call }) => {
    const r = await call({ type: "sextant/robot/dock", vacuum: thing.robot, floor, x, y });
    if (!r) return null;
    return r.fit ? `Dock marked: ${r.fit.pairs.length} points agree to ${fmtNum(r.fit.rms_m, 2)} m` : "Dock marked";
  },
});
