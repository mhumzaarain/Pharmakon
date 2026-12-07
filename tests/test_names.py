"""What a typed plant name resolves to, offline.

`server/names.py` holds one tier of the spec's three: the plants that already
have a committed result file. So these tests pin two things.

**The resolution itself**, including the two answers it would be dishonest to
collapse: a name that reaches two plants is `"several"` and never a guess, and a
name that reaches none is `"none"` -- which is a fact about this checkout and
not evidence about the plant, the sentence the page is required to say.

**That resolving cannot ask anybody.** Proved twice, by namespace and by
sabotage, the way `tests/test_app.py` proves it of the routes: nothing that
fetches is reachable from the module at all, and resolution still answers with
name resolution, urllib and HTTP connection setup all raising.
"""
import ast
import http.client
import pathlib
import socket
import urllib.request

import pytest

from server.app import _available
from server.names import names_of, resolve_committed

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAMES_PY = ROOT / "server" / "names.py"

# The two plants this checkout ships, in the shape `_available()` builds. Written
# out rather than read off the disk so the behaviour below is pinned to values a
# reader can see, and compared against the real thing in
# `test_the_entries_the_app_builds_are_the_shape_this_module_resolves_against`.
POPPY = {"slug": "papaver-somniferum", "ok": True, "query": "Papaver somniferum",
         "retrieved": "2026-12-04", "survivors": 259, "text": "259 compounds survive"}
FOXGLOVE = {"slug": "digitalis-purpurea", "ok": True, "query": "Digitalis purpurea",
            "retrieved": "2026-12-05", "survivors": 179, "text": "179 compounds survive"}
BOTH = [POPPY, FOXGLOVE]

# A file this build cannot read: listed by `_available()` with its slug and the
# reason, and carrying no `query` at all.
STALE = {"slug": "salix-alba", "ok": False, "text": "not listed as a plant, because..."}

# Two names sharing their first two words, which this checkout does not contain.
# The brief's hard requirement -- "papaver somniferum" must be exact and must not
# drag in a second plant -- is only testable against something it could drag in.
SUBSPECIES = {"slug": "papaver-somniferum-setigerum", "ok": True,
              "query": "Papaver somniferum subsp. setigerum",
              "retrieved": "2026-12-05", "survivors": 12, "text": "12 compounds survive"}
ORIENTALE = {"slug": "papaver-orientale", "ok": True, "query": "Papaver orientale",
             "retrieved": "2026-12-05", "survivors": 30, "text": "30 compounds survive"}


def test_the_full_scientific_name_resolves_to_exactly_one_plant():
    found = resolve_committed("Papaver somniferum", BOTH)
    assert found["kind"] == "exact"
    assert [e["slug"] for e in found["matches"]] == ["papaver-somniferum"]


def test_the_full_name_does_not_drag_in_a_second_plant_that_starts_with_it():
    """The brief's one hard requirement about matching. An exact name is answered
    by the plants called exactly that, so a longer name beginning with those two
    words cannot turn a reader's precise answer into a disambiguation."""
    found = resolve_committed("papaver somniferum", [POPPY, SUBSPECIES, FOXGLOVE])
    assert found["kind"] == "exact"
    assert [e["slug"] for e in found["matches"]] == ["papaver-somniferum"]


def test_the_slug_resolves_too_so_a_url_pasted_into_the_box_works():
    assert resolve_committed("papaver-somniferum", BOTH)["matches"] == [POPPY]


@pytest.mark.parametrize("typed", ["  PAPAVER   SOMNIFERUM  ", "papaver somniferum",
                                   "Papaver Somniferum", "PAPAVER-SOMNIFERUM"])
def test_case_and_surrounding_whitespace_are_ignored(typed):
    assert resolve_committed(typed, BOTH)["matches"] == [POPPY]


def test_a_genus_typed_alone_resolves_against_the_first_word_of_the_name():
    found = resolve_committed("papaver", BOTH)
    assert found["kind"] == "exact" and found["matches"] == [POPPY]


def test_the_species_epithet_alone_resolves_as_a_word_of_the_name_too():
    """A reader looking at "Papaver somniferum" on the page and typing the second
    half of it is not making a mistake, and a dead end there would be one."""
    assert resolve_committed("somniferum", BOTH)["matches"] == [POPPY]


def test_a_prefix_of_a_word_matches_and_a_fragment_from_the_middle_does_not():
    """The prefix-not-substring decision, pinned as behaviour.

    Under a substring rule "ferum" and "urpure" would both match, and so would
    "a" -- every entry, every time, which makes `kind` worthless. Under this one
    a name is matched by how somebody starts typing it.
    """
    assert resolve_committed("somnif", BOTH)["matches"] == [POPPY]
    assert resolve_committed("digit", BOTH)["matches"] == [FOXGLOVE]
    assert resolve_committed("ferum", BOTH)["kind"] == "none"
    assert resolve_committed("urpure", BOTH)["kind"] == "none"
    assert resolve_committed("a", BOTH)["kind"] == "none"


def test_a_genus_shared_by_two_committed_plants_is_several_and_not_a_guess():
    found = resolve_committed("papaver", [POPPY, ORIENTALE, FOXGLOVE])
    assert found["kind"] == "several"
    assert [e["slug"] for e in found["matches"]] == ["papaver-somniferum", "papaver-orientale"]


def test_matches_keep_the_order_the_entries_had():
    """The order a reader is offered two plants in is not evidence about either,
    so it is the index's order and not a ranking this module invented."""
    found = resolve_committed("papaver", [ORIENTALE, POPPY])
    assert [e["slug"] for e in found["matches"]] == ["papaver-orientale", "papaver-somniferum"]


def test_a_name_no_committed_plant_has_is_none_and_not_an_error():
    found = resolve_committed("Salix alba", BOTH)
    assert found["kind"] == "none" and found["matches"] == []
    assert found["typed"] == "Salix alba"


@pytest.mark.parametrize("typed", ["", "   ", "\t\n", None])
def test_nothing_typed_is_its_own_kind_not_a_failed_search(typed):
    """"empty" and "none" are different claims: one searched and found nothing,
    the other never searched. A blank box reported as "no such plant" would be
    this tool inventing a result for a question nobody asked."""
    found = resolve_committed(typed, BOTH)
    assert found["kind"] == "empty" and found["matches"] == [] and found["typed"] == ""


def test_a_result_file_this_build_cannot_read_is_still_findable_by_its_slug():
    """It is listed on the index for a reason: a plant that quietly vanished from
    a search because its file is stale would be the silent failure the schema
    guard exists to make loud."""
    found = resolve_committed("salix-alba", [POPPY, STALE])
    assert found["kind"] == "exact" and found["matches"] == [STALE]
    # And it has no scientific name to be matched by, so the slug is the whole of
    # what `names_of` can offer for it.
    assert names_of(STALE) == ["salix-alba", "salix alba"]


def test_an_unreadable_entry_does_not_crash_the_resolver_on_a_typed_name():
    """`entry.get("query")` and not `entry["query"]`: the one shape of entry that
    lacks the key is exactly the one a stale file produces, and a KeyError here
    would take the whole search page down with it."""
    assert resolve_committed("Papaver somniferum", [STALE, POPPY])["matches"] == [POPPY]


def test_the_entries_the_app_builds_are_the_shape_this_module_resolves_against():
    """The constants above are hand-written, so this is what keeps them honest:
    the real `_available()` entries resolve the same way."""
    entries = _available()
    assert [e["slug"] for e in entries] == ["digitalis-purpurea", "papaver-somniferum"]
    for typed, slug in (("Papaver somniferum", "papaver-somniferum"),
                        ("papaver", "papaver-somniferum"),
                        ("Digitalis purpurea", "digitalis-purpurea"),
                        ("purpurea", "digitalis-purpurea")):
        found = resolve_committed(typed, entries)
        assert found["kind"] == "exact", typed
        assert [e["slug"] for e in found["matches"]] == [slug], typed


# ------------------------------------------------------------- no network, ever
def test_names_py_imports_nothing_that_could_fetch():
    """Proof by namespace, as for server/app.py: `fetch`, `run_chain` and every
    step function are not reachable from this module at all, and neither is a
    socket -- so no later edit can wire the live tiers in by accident while the
    offline one still claims to be offline."""
    tree = ast.parse(NAMES_PY.read_text("utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                 for alias in node.names}
    assert imported == {"__future__"}
    used = ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})
    assert not used & {"fetch", "run_chain", "resolve_name", "urlopen", "urlretrieve",
                       "requests", "httpx", "socket", "CALLS", "RESULTS_DIR"}
    assert not {n for n in used if n.startswith("step")}


def test_resolution_answers_with_every_way_out_of_the_process_sabotaged(monkeypatch):
    """Stronger than the namespace proof: the layers underneath it. An upstream
    outage must never be able to look like absence of data, and the only way to
    guarantee that of a name lookup is for it to be incapable of asking."""
    def refuse(*a, **k):
        raise AssertionError("resolving a committed name must not touch the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", refuse)
    assert resolve_committed("Papaver somniferum", _available())["kind"] == "exact"
    assert resolve_committed("Salix alba", _available())["kind"] == "none"
