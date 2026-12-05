// Type-to-find for dropdowns, with no DOM, so the tests can import it.
/** Text for type-to-find: lower case, with the : and - of a MAC dropped, so
 *  "EE:EC:00", "ee-ec-00" and "eeec00" all read the same. NFKC and one sigma
 *  so "ΚΟΣ" finds "ΚΟΣΜΟΣ" (lower case gives a final ς to the first only). */
const findKey = (s) => String(s ?? "").normalize("NFKC").toLowerCase().replace(/ς/g, "σ").replace(/[:\-\s]/g, "");

/** A test for options against what was typed, the query read once: an option
 *  matches on its label or any of its `find` texts (a MAC, or a list of them,
 *  that the label may not show). An empty query matches all. */
export function optionMatcher(query) {
  const q = findKey(query);
  return (option) => !q || [option.label, ...[option.find ?? []].flat()].some((t) => findKey(t).includes(q));
}

export const optionMatches = (option, query) => optionMatcher(query)(option);
