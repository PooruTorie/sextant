// Type-to-find for dropdowns, with no DOM, so the tests can import it.
/** Text for type-to-find: lower case, with the : and - of a MAC dropped, so
 *  "EE:EC:00", "ee-ec-00" and "eeec00" all read the same. */
const findKey = (s) => String(s ?? "").toLowerCase().replace(/[:\-\s]/g, "");

/** Whether a dropdown option matches what was typed: its label, or its `find`
 *  text (a MAC or address the label does not show). An empty query matches all. */
export function optionMatches(option, query) {
  const q = findKey(query);
  return !q || findKey(option.label).includes(q) || findKey(option.find).includes(q);
}
