/* Shows and hides rows. That is the whole job.
 *
 * This file writes no text into the page: it never assigns innerHTML,
 * textContent or value, and it never builds a sentence. Every string on the
 * page was built in server/present.py and rendered by the server, including the
 * "no row matches this filter" line, which is in the markup from the start and
 * is only unhidden here. A second implementation of the verdict rules in
 * JavaScript -- a count, a grade, a re-sorted "ranking" -- is the one thing this
 * file may never grow into, because nothing would catch it drifting from the
 * Python.
 *
 * What it does to a row is `hidden`, and nothing else. It does not reorder the
 * rows, it does not count the survivors into the page, and it reads only the
 * data- attributes present.compound_view put there, each of which is a string
 * that same module already wrote into the row a reader is looking at. The one
 * number it handles is the QED threshold: reading data-qed with parseFloat is a
 * comparison against what the cell already says, not a second formatting of it,
 * and a row whose QED is absent parses as NaN and fails the comparison -- it is
 * hidden by the filter, which the filter's own label says it will be.
 *
 * It is also optional: with JavaScript off, every row is already visible and
 * every verdict already rendered. The filters just stop responding.
 */
(function () {
  "use strict";

  var table = document.getElementById("rows");
  var filters = document.getElementById("filters");
  if (!table || !filters) { return; }

  var groups = Array.prototype.slice.call(table.querySelectorAll("tbody.compound"));
  var selects = Array.prototype.slice.call(filters.querySelectorAll("select[data-filter]"));
  var nameInput = document.getElementById("name-filter");
  var qedInput = document.getElementById("qed-filter");
  var noMatch = document.getElementById("no-match");

  function nameOf(group) {
    var cell = group.querySelector(".name");
    return cell ? cell.textContent.toLowerCase() : "";
  }

  function matches(group, wanted, needle, floor) {
    for (var i = 0; i < wanted.length; i += 1) {
      if (group.dataset[wanted[i][0]] !== wanted[i][1]) { return false; }
    }
    if (!isNaN(floor) && !(parseFloat(group.dataset.qed) >= floor)) { return false; }
    return needle === "" || nameOf(group).indexOf(needle) !== -1;
  }

  function apply() {
    var wanted = [];
    selects.forEach(function (select) {
      if (select.value !== "") { wanted.push([select.dataset.filter, select.value]); }
    });
    var needle = nameInput ? nameInput.value.trim().toLowerCase() : "";
    var floor = qedInput ? parseFloat(qedInput.value) : NaN;
    var filtering = wanted.length !== 0 || needle !== "" || !isNaN(floor);
    var shown = 0;
    groups.forEach(function (group) {
      var ok = matches(group, wanted, needle, floor);
      group.hidden = !ok;
      if (ok) { shown += 1; }
    });
    // Only while a filter is actually set. The line it unhides says no row
    // matches THIS FILTER, and on a result with no rows at all -- a plant whose
    // survivors are none -- that sentence would blame the filter for an empty
    // table that is a fact about the data. `shown` is read here and nowhere
    // else: no count computed in this file is ever shown to a reader.
    if (noMatch) { noMatch.hidden = shown !== 0 || !filtering; }
  }

  selects.forEach(function (select) { select.addEventListener("change", apply); });
  if (nameInput) { nameInput.addEventListener("input", apply); }
  if (qedInput) { qedInput.addEventListener("input", apply); }
  apply();
}());
