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
 *   orderIntact      row i still carries row i's attributes object
 *   datasetsIntact   no attribute value changed, against a copy taken before the
 *                    script was evaluated: it is allowed to hide, and that is all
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

// A serialised copy of every row's attributes, taken BEFORE the script is
// evaluated: app.js calls apply() at load, so a snapshot made afterwards would
// already contain whatever it had written. A copy and not a reference, because
// `g.dataset === input.rows[i].dataset` compares an object with itself and is an
// assertion that cannot fail -- which is worse than no assertion, since it tells
// a reader the attributes are checked while nothing checks them.
const datasetsBefore = input.rows.map((row) => JSON.stringify(row.dataset));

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
// Still a reference comparison, and deliberately: this one says row i is still
// carrying row i's attributes object, so a reordering of the rows this harness
// handed over would show up here. It is not a claim about the DOM, which this
// fake exposes no way to reorder.
out.orderIntact = groups.every((g, i) => g.dataset === input.rows[i].dataset);
// And this one is a value comparison against the copy taken before the run: a
// script that rewrote `data-phase` or added an attribute of its own would be
// caught here and, as the tests prove, nowhere else.
out.datasetsIntact = groups.every((g, i) => JSON.stringify(g.dataset) === datasetsBefore[i]);
process.stdout.write(JSON.stringify(out));
