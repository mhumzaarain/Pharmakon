/* Runs the SHIPPED server/static/app.js and reports what it hid.
 *
 *   node tests/filter_harness.js <path to the script> <path to the input JSON>
 *
 * The script under test is read from the path given and evaluated as-is: this
 * harness holds no copy of it and no excerpt of it, so a test that passes here
 * is a statement about the file the browser loads. The DOM below is a fake with
 * exactly the surface app.js touches and nothing else -- no jsdom, no network,
 * no dependencies beyond node's own `fs` and `vm`.
 *
 * Input JSON:
 *   rows      [{dataset: {...}, name: "..."}]   one per <tbody class="compound">,
 *                                               in the order the page rendered them
 *   selects   ["verdict", ...]                  the data-filter keys of the controls
 *   scenarios [{selects: {verdict: "..."}, name: "...", qed: "..."}]
 *                                               control values to apply, in order
 *
 * Output JSON on stdout:
 *   scenarios [{visible: [row index, ...], noMatchHidden: bool}]
 *   orderIntact / datasetsIntact   that the script moved no row and rewrote no
 *                                  attribute: it is allowed to hide, and that is all
 *
 * It exits non-zero rather than reporting anything if it could not capture the
 * script's own apply(): a harness that quietly tested nothing would be worse
 * than no harness, which is the defect it exists to answer.
 */
"use strict";
const fs = require("fs");
const vm = require("vm");

const [scriptPath, inputPath] = process.argv.slice(2);
const input = JSON.parse(fs.readFileSync(inputPath, "utf8"));

let apply = null;
const register = (_event, fn) => { apply = fn; };

const groups = input.rows.map((row) => ({
  dataset: row.dataset,
  hidden: false,
  querySelector: (sel) => (sel === ".name" ? { textContent: row.name } : null),
}));
const selects = input.selects.map((key) => ({
  dataset: { filter: key }, value: "", addEventListener: register,
}));
const nameInput = { value: "", addEventListener: register };
const qedInput = { value: "", addEventListener: register };
const noMatch = { hidden: true };
const byId = {
  rows: { querySelectorAll: () => groups },
  filters: { querySelectorAll: () => selects },
  "name-filter": nameInput,
  "qed-filter": qedInput,
  "no-match": noMatch,
};
const document = { getElementById: (id) => (id in byId ? byId[id] : null) };

vm.runInNewContext(fs.readFileSync(scriptPath, "utf8"), { document });

if (typeof apply !== "function") {
  console.error("the script registered no listener, so this harness drove nothing");
  process.exit(2);
}

const out = { scenarios: [] };
input.scenarios.forEach((scenario) => {
  const wanted = scenario.selects || {};
  selects.forEach((select) => { select.value = wanted[select.dataset.filter] || ""; });
  nameInput.value = scenario.name || "";
  qedInput.value = scenario.qed || "";
  apply();
  out.scenarios.push({
    visible: groups.reduce((keep, g, i) => (g.hidden ? keep : keep.concat([i])), []),
    noMatchHidden: noMatch.hidden,
  });
});
out.orderIntact = groups.every((g, i) => g.dataset === input.rows[i].dataset);
out.datasetsIntact = groups.every(
  (g, i) => JSON.stringify(g.dataset) === JSON.stringify(input.rows[i].dataset));
process.stdout.write(JSON.stringify(out));
