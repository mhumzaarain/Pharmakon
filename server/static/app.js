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
  var noMatch = document.getElementById("no-match");

  function nameOf(group) {
    var cell = group.querySelector(".name");
    return cell ? cell.textContent.toLowerCase() : "";
  }

  function matches(group, wanted, needle) {
    for (var i = 0; i < wanted.length; i += 1) {
      if (group.dataset[wanted[i][0]] !== wanted[i][1]) { return false; }
    }
    return needle === "" || nameOf(group).indexOf(needle) !== -1;
  }

  function apply() {
    var wanted = [];
    selects.forEach(function (select) {
      if (select.value !== "") { wanted.push([select.dataset.filter, select.value]); }
    });
    var needle = nameInput ? nameInput.value.trim().toLowerCase() : "";
    var shown = 0;
    groups.forEach(function (group) {
      var ok = matches(group, wanted, needle);
      group.hidden = !ok;
      if (ok) { shown += 1; }
    });
    if (noMatch) { noMatch.hidden = shown !== 0; }
  }

  selects.forEach(function (select) { select.addEventListener("change", apply); });
  if (nameInput) { nameInput.addEventListener("input", apply); }
  apply();
}());
