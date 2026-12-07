"""The schema guard on committed result files, and the page that renders one.

What the page half of this file is for: the browser must say exactly what the
terminal says, and it must say it without calling a database. So these tests pin
three things that no amount of care in a template would keep on its own --

  mechanism, not intent   every placed expression in every template is a plain
                          lookup, and stripping the markup out of a template
                          leaves no prose: there is nowhere for a second version
                          of a claim to live
  no network              nothing that fetches is even imported into server/app.py,
                          and a page renders with every socket and every opener
                          sabotaged
  the carried traps       ChEMBL's -1.0 phase sentinel, the 496-character name,
                          and a record whose assay type ChEMBL left unset -- the
                          last of which poppy does not contain, so it is served
                          from a synthetic result file instead of trusted to the
                          one plant that ships
"""
import ast
import copy
import http.client
import json
import pathlib
import re
import shutil
import socket
import subprocess
import urllib.request
from html import unescape

import pytest
from conftest import c_with_state, find
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient
from jinja2 import StrictUndefined
from markupsafe import escape

from server import present
from server.app import RESULTS_DIR, _available, _result_path, _typed_name, app, templates
from server.chain import SCHEMA, SchemaMismatch, load_result

client = TestClient(app)

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "server" / "templates"
STATIC_DIR = ROOT / "server" / "static"
APP_PY = ROOT / "server" / "app.py"

# What the four guards below are bound to. Review I7: they were bound to
# `TEMPLATE_DIR.glob("*.html")` and to two literal paths, APP_JS and APP_CSS,
# while app.py:46 mounts the WHOLE static directory and nothing asserted that
# directory holds only two files. The reviewer injected server/static/extra.js
# (writing textContent, calling toFixed, holding "a promising candidate worth
# backing") and server/static/extra.css (`content: "approved: "`, a
# [data-verdict] rule, `.caveat{display:none}`), loaded BOTH from base.html, and
# all 357 tests passed: `_template_violations` does not object to a second
# <script src> or <link>, because only `https?://` is forbidden there.
#
# So the binding is discovery, not a list. Every .js and .css the directory holds
# is guarded, `rglob` so a subdirectory cannot escape (M-A3, for the templates
# too), and base.html's own asset references are required to resolve to exactly
# the files on disk -- in both directions, so neither an unguarded asset nor an
# unreferenced one can sit there unnoticed.
def _templates_in(directory: pathlib.Path) -> list[pathlib.Path]:
    """Every template, at any depth. `glob` left templates/partials/ ungoverned."""
    return sorted(directory.rglob("*.html"))


def _assets_in(directory: pathlib.Path, suffix: str) -> list[pathlib.Path]:
    return sorted(directory.rglob(f"*{suffix}"))


TEMPLATES = _templates_in(TEMPLATE_DIR)
SCRIPTS = _assets_in(STATIC_DIR, ".js")
STYLESHEETS = _assets_in(STATIC_DIR, ".css")
APP_JS = STATIC_DIR / "app.js"
APP_CSS = STATIC_DIR / "app.css"
# Every local asset a template actually loads, as the path it is served at.
ASSET_REFERENCE = re.compile(r'(?:<script[^>]*\ssrc|<link[^>]*\shref)="(/static/[^"]+)"')


def _assets_loaded_by(templates: list[pathlib.Path]) -> set[str]:
    return {m for path in templates
            for m in ASSET_REFERENCE.findall(path.read_text("utf-8"))}

POPPY = "/plant/papaver-somniferum"
SURVIVORS = 259          # rows the committed result renders; the file is frozen
HELD = 366               # every compound in it, the 107 the local filter dropped included
WITH_CAVEATS = 95        # of those rows, the ones carrying a caveat beside the verdict
# Rows whose family mark uses the "NOT a new lead" wording. 16 until Task 12,
# then 19: MEASURED, NOT ACTIVE used to word the mark for itself ("may be a
# less active relative"), which the Task 12 review ruled a regression, so its
# four family rows now carry the literal mark like every other verdict. One of
# them, CNP0236036.3, is also one of the 16 rows the gate moved. Then 24: the
# final review found PRECURSOR TO A KNOWN DRUG returning above the
# unconditional mark, so poppy's five precursor rows had never carried it.
FAMILY_MARKED = 24
# Of those, the PRECURSOR rows the C1 fix added. Named rather than counted,
# because three of foxglove's own precursor rows store
# `class_contains_approved_drug: true` beside an approved ACETYLDIGITOXIN form:
# the compound's own record named an approved drug in its own ChEMBL class and
# the row shipped unmarked, which is the sentence a3c69da exists to make
# impossible.
PRECURSOR_FAMILY = ["CNP0135844.5", "CNP0144618.4", "CNP0247089.0", "CNP0247089.4",
                    "CNP0262838.0"]
# The four that gained the literal mark, and the one of them that moved verdict.
MEASURED_NOT_ACTIVE_FAMILY = ["CNP0135844.3", "CNP0236036.0", "CNP0236036.3", "CNP0247089.5"]
MOVED_BY_THE_GATE = "CNP0236036.3"
STRONG_AND_MARKED = 4    # of those, the ones whose own measured evidence is strong anyway

# Four compounds whose pages are what Task 10 is for, each carrying a different
# shape of evidence. The ids are the frozen file's own.
MORPHINE = "CNP0144618.2"       # exact match, approved drug, 10 cited records of 19 proteins
SKELETON = "CNP0144618.5"       # connectivity class: six ChEMBL forms and a range
PAPAVERINE = "CNP0102713.0"     # measured, strongest value a screening readout
FILTERED_OUT = "CNP0138044.0"   # dropped before ChEMBL: never looked up, not "no data"

# The canary: a plant none of the above was tuned against. Its numbers are its
# own committed file's, and they are deliberately nothing like poppy's.
FOXGLOVE = "/plant/digitalis-purpurea"
FOXGLOVE_SURVIVORS = 179        # of 217 held; poppy's are 259 of 366


def compound_url(identifier: str) -> str:
    return f"{POPPY}/{identifier}"


def as_rendered(text: str) -> str:
    """One of our strings as Jinja's autoescaping writes it into the markup.

    markupsafe is Jinja's own escaper, so this cannot drift from the templates:
    26 caveats hold an apostrophe ("COCONUT's"), which reaches the page as
    `&#39;` and would make a naive substring assertion pass or fail for the
    wrong reason.
    """
    return str(escape(text))


def _says(sentence: str, page: str) -> bool:
    """One of our sentences is on the page -- and is a sentence.

    Review I9, the eighth class of assertion on this branch that could not fail
    the way it implied, and the only one that is four of them at once.
    `assert present.PAGE["no_verdict"] in text` is VACUOUS the moment the
    constant is empty, because `"" in x` is True for every x in Python. Emptying
    `PAGE["no_verdict"]` left all 357 tests passing while 107 compound pages
    would have served a blank where a claim belongs -- measured, not argued.
    `REFUSALS[404]` and `UNREADABLE_RESULT` had the same shape, and
    `COMPOUNDS_THAT_DO` was asserted nowhere at all.

    So the repair is a function every such assertion goes through, not four
    mended lines: the next one written in the old shape is the one that matters,
    and a helper is what a reader copies. The non-emptiness is an `assert` and
    not part of the returned bool, so the failure names the real fault -- an
    empty constant -- instead of reporting that a page is missing a sentence
    nobody wrote.

    `test_no_sentence_this_suite_looks_for_can_be_emptied_unnoticed` empties each
    of the five and requires the assertion to fail.
    """
    assert sentence, "the constant under test is empty, so `in` would pass on any page"
    return as_rendered(sentence) in page


def _does_not_say(sentence: str, page: str) -> bool:
    """The mirror. `assert X not in page` FAILS when X is emptied rather than
    passing, so it is not the same hazard -- but it stops testing what it names,
    and the reason it fails would be a mystery. Same guard, same message."""
    assert sentence, "the constant under test is empty, so `not in` would fail on any page"
    return as_rendered(sentence) not in page


@pytest.fixture(scope="session")
def page():
    """The poppy page, rendered once.

    259 rows with their evidence underneath is a megabyte of markup; every
    read-only test below asks about the same one, and rendering it per test made
    this file slower than the rest of the suite put together.
    """
    r = client.get(POPPY)
    assert r.status_code == 200
    return r.text


@pytest.fixture(scope="session")
def outside_details(page):
    """The page with every collapsible evidence block deleted.

    What is left is what a reader sees before clicking anything, which is where
    a verdict, its headline and its caveats have to be.
    """
    stripped = re.sub(r"<details.*?</details>", "", page, flags=re.DOTALL)
    assert "<details" in page and "<details" not in stripped
    return stripped


def _identifiers(source: str) -> set[str]:
    """Every name and attribute mentioned in a Python source file.

    Read off the syntax tree rather than the text, so a docstring or a comment
    that names `fetch` to say it is not used cannot make the scan fail, and a
    call that really is there cannot hide behind one.
    """
    tree = ast.parse(source)
    return ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})


def _without_comments(source: str) -> str:
    """JavaScript with its comments removed, for the same reason."""
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.DOTALL)


def test_the_schema_constant_is_version_three():
    assert SCHEMA == "pharmakon/result/3"


def test_a_schema_1_file_is_refused_not_half_rendered(tmp_path):
    """A schema-1 file has no headlines and no aggregates, so rendering it
    against schema-2 expectations would show blanks where numbers belong. (This
    said "poppy's committed file is schema 1 today"; it has been schema 2 since
    the headlines were frozen into it -- review M-C6.)"""
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"schema": "pharmakon/result/1", "compounds": []}), "utf-8")
    with pytest.raises(SchemaMismatch, match="pharmakon/result/1"):
        load_result(p)


def test_a_file_with_no_schema_at_all_is_refused(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"compounds": []}), "utf-8")
    with pytest.raises(SchemaMismatch):
        load_result(p)


def test_a_schema_2_file_loads_unchanged(tmp_path):
    """The guard must not be a wall: a current file comes back exactly as written."""
    body = {"schema": SCHEMA, "query": "Papaver somniferum", "compounds": []}
    p = tmp_path / "x.json"
    p.write_text(json.dumps(body), "utf-8")
    assert load_result(p) == body


def test_the_message_names_both_schemas_so_the_fix_is_obvious(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"schema": "pharmakon/result/1"}), "utf-8")
    with pytest.raises(SchemaMismatch) as e:
        load_result(p)
    assert "pharmakon/result/1" in str(e.value) and SCHEMA in str(e.value)
    assert "--refresh" in str(e.value)


# --------------------------------------------------------------- the two routes
def test_index_lists_the_plants_that_ship_ready():
    r = client.get("/")
    assert r.status_code == 200 and "Papaver somniferum" in r.text
    # What "ready" means, in the same line as the name.
    assert "259 compounds survive the filter" in r.text
    assert 'href="/plant/papaver-somniferum"' in r.text


def test_plant_page_renders_the_committed_result():
    r = client.get(POPPY)
    assert r.status_code == 200
    assert "APPROVED DRUG" in r.text and "morphine" in r.text
    assert r.text.count('<tbody class="compound"') == SURVIVORS


def test_a_second_plant_renders_from_its_committed_result():
    """Foxglove, the first plant nobody tuned anything against.

    Every threshold, sentence and verdict in this project was written while
    looking at poppy. This asserts the page renders a result it never saw during
    that work, off the disk, with no call to anything -- and it is why the
    foxglove result is committed data like poppy's rather than a live fetch.
    """
    r = client.get(FOXGLOVE)
    assert r.status_code == 200 and "Digitalis purpurea" in r.text
    assert r.text.count('<tbody class="compound"') == FOXGLOVE_SURVIVORS
    # Its own digoxin, digitoxin, acetyldigitoxin and deslanoside are approved
    # drugs, so the family rule fires here on their relatives.
    assert "APPROVED DRUG" in r.text and "digoxin" in r.text
    assert "NOT a new lead" in unescape(r.text)
    # The first run of this plant hit nine UniChem HTTP 500s and shipped nine
    # NO VERDICT rows; re-running once UniChem recovered resolved all nine, so
    # there is no outage in this file to assert about. The outage path is pinned
    # by tests instead of by data -- see test_an_outage_never_reads_like_absence
    # _of_data here and the attribution tests in test_verdict.py -- which is
    # where it belongs, since whether a public database is up is not ours to fix.
    assert "NO VERDICT" not in r.text


def test_index_now_lists_both_plants():
    body = client.get("/").text
    assert "Papaver somniferum" in body and "Digitalis purpurea" in body


# ------------------------------------- the search box, and what it can reach
# The spec's first sentence about this UI is "by one command, with a search box",
# its first goal is "a search box accepts a plant name", and its route table
# defines `/` as "search box; lists the plants that ship ready". Only the second
# half of that line was built: `/` listed two plants and had no box, and 437
# tests and twenty reviews passed over it, because every guard in this file
# forbids and none of them required the element.
#
# So these require it, and they require it in the rendered page and not only in
# the template -- and each is proved by deleting the thing it names.
INPUT_NAMED_Q = re.compile(r'<input[^>]*\bname="q"')
INDEX_HTML = TEMPLATE_DIR / "index.html"
# The line of index.html that carries the box's reach, for the deletion proof,
# in the shape CARRIED_BY uses for the plant page.
CARRIES_THE_SCOPE = '<p class="note">{{ page.search_scope }}</p>\n'
CARRIES_THE_INPUT = '  <input type="text" id="q" name="q">\n'


def test_the_index_template_has_a_form_with_a_text_input_named_q():
    """The absent element, required rather than merely not forbidden.

    Asserted as one element and not as three independent substrings (review
    finding 7): the input and the button are inside the `<form>` that posts to
    /search, because an input outside it would break submission and satisfy
    every separate assertion.
    """
    source = INDEX_HTML.read_text("utf-8")
    form = re.search(r"<form\b[^>]*>(.*?)</form>", source, flags=re.DOTALL)
    assert form, "index.html has no form at all"
    opening, inside = form.group(0)[:form.group(0).index(">") + 1], form.group(1)
    assert 'method="post"' in opening and 'action="/search"' in opening
    assert INPUT_NAMED_Q.search(inside), "the form holds no input named q"
    assert re.search(r'<label[^>]*\bfor="q"', inside), "the input is not labelled"
    assert re.search(r'<button[^>]*type="submit"', inside), "the form cannot be submitted"
    assert INPUT_NAMED_Q.findall(source) == INPUT_NAMED_Q.findall(inside)
    # Review finding 2: the route reads the body with `parse_qsl`, which reads
    # one encoding. `enctype="multipart/form-data"` here would make every search
    # report an unreadable submission, and no test would notice, because
    # TestClient posts urlencoded whatever the template says.
    enctype = re.search(r'enctype="([^"]*)"', opening)
    assert enctype is None or enctype.group(1) == "application/x-www-form-urlencoded", (
        f'enctype={enctype.group(1)!r} is not what server/app.py:_typed_name can read')


def test_the_box_is_in_the_page_a_reader_gets_and_needs_no_javascript():
    """In the response, not in the template: a form a route never renders is not
    a search box. `method="post" action="/search"` with a submit button is the
    whole mechanism -- app.js is the row filter and is not given a second job, so
    the box works with JavaScript off."""
    body = client.get("/").text
    assert INPUT_NAMED_Q.search(body), "the index serves no input named q"
    assert 'action="/search"' in body and 'method="post"' in body
    assert _says(present.PAGE["search_label"], body)
    assert _says(present.PAGE["search_button"], body)
    assert _script_violations(APP_JS.read_text("utf-8")) == []


def test_deleting_the_input_is_caught_by_that_assertion(tmp_path, monkeypatch):
    """The proof the requirement is wired to the page: with the input deleted the
    page still renders, and the assertion above fails. That is exactly the state
    the repository shipped in."""
    html = _page_with_template_edited(tmp_path, monkeypatch, CARRIES_THE_INPUT, "",
                                      template="index.html", url="/")
    assert not INPUT_NAMED_Q.search(html)
    assert "<html" in html


def test_the_page_says_what_the_box_can_reach_before_anybody_types():
    """A caveat renders beside the thing it qualifies. A box that takes a plant
    name reads as a box that can answer about plants, so what it actually
    searches is on the page with it -- not in the answer it gives afterwards,
    and not behind a click."""
    body = client.get("/").text
    assert _says(present.PAGE["search_scope"], body)
    assert _says(present.SEARCH_ONLY_COMMITTED, body)
    assert _says(present.SEARCH_NEEDS_THE_TIERS, body)


def test_the_scope_note_is_the_claims_themselves_and_not_a_rewording():
    """One source per claim. Two wordings of "only the committed results" would
    be two claims free to drift, which is the defect present.py exists against."""
    assert present.SEARCH_ONLY_COMMITTED in present.PAGE["search_scope"]
    assert present.SEARCH_NEEDS_THE_TIERS in present.PAGE["search_scope"]


def test_deleting_the_scope_note_is_caught(tmp_path, monkeypatch):
    html = _page_with_template_edited(tmp_path, monkeypatch, CARRIES_THE_SCOPE, "",
                                      template="index.html", url="/")
    assert not _says(present.PAGE["search_scope"], html)
    assert INPUT_NAMED_Q.search(html), "the box went with it, so this proves nothing"


# The three claims the no-match sentence has to make, each pinned by the words
# that MAKE it that claim. `_says(present.SEARCH_NOT_EVIDENCE, page)` is
# non-vacuous against emptying -- `_says` guards that -- but it reads the same
# constant the page was built from, so a rewording that quietly dropped the claim
# would pass it. These are what a rewording has to survive.
CLAIMED_BY = {
    "only the committed files": (present.SEARCH_ONLY_COMMITTED,
                                 ("only the plants", "committed", "this checkout")),
    "not evidence about the plant": (present.SEARCH_NOT_EVIDENCE,
                                     ("not evidence about the plant", "has not run it")),
    "the tiers are not built": (present.SEARCH_NEEDS_THE_TIERS,
                                ("common names", "alias table", "GBIF", "not built yet")),
}


@pytest.mark.parametrize("claim", list(CLAIMED_BY))
def test_each_claim_about_the_box_s_reach_still_makes_that_claim(claim):
    sentence, words = CLAIMED_BY[claim]
    assert sentence
    for word in words:
        assert word.lower() in sentence.lower(), (
            f"{claim}: {word!r} is gone, so the claim is not made")


def _two_papavers(monkeypatch, tmp_path) -> None:
    """Two committed plants of one genus, which this checkout does not ship.

    "several" is a real path with real copy and the two plants here share no
    genus, so it is reachable only from synthetic files -- and it must be
    reachable from something, because redirecting to the first of two matches is
    the shortest way to break the spec's seventh goal.
    """
    for name, query in (("papaver-orientale", "Papaver orientale"),
                        ("papaver-somniferum", "Papaver somniferum")):
        result = _one_compound_result(c_with_state("measured"))
        result["query"] = query
        (tmp_path / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False), "utf-8")
    monkeypatch.setattr("server.app.RESULTS_DIR", tmp_path)


def _several_search_page(monkeypatch, tmp_path) -> str:
    _two_papavers(monkeypatch, tmp_path)
    r = client.post("/search", data={"q": "papaver"})
    assert r.status_code == 200
    return r.text


def _no_match_search_page(monkeypatch, tmp_path) -> str:
    """A common name, which is exactly what this build cannot resolve: the alias
    table that would is plan 4 `plant-names`, and GBIF resolves no common name at
    all."""
    r = client.post("/search", data={"q": "opium poppy"}, follow_redirects=False)
    assert r.status_code == 200
    return r.text


def _nothing_typed_search_page(monkeypatch, tmp_path) -> str:
    r = client.post("/search", data={"q": "   "}, follow_redirects=False)
    assert r.status_code == 200
    return r.text


def test_an_exact_name_lands_on_that_plant_s_committed_page():
    """303 and not a render: the bookmarked URL stays the one the page is served
    from, and the box does not become a second renderer free to disagree with
    /plant/{slug} about the same file."""
    r = client.post("/search", data={"q": "papaver somniferum"}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == POPPY
    followed = client.post("/search", data={"q": "Papaver somniferum"})
    assert followed.status_code == 200
    assert followed.text.count('<tbody class="compound"') == SURVIVORS


@pytest.mark.parametrize("typed,where", [
    ("papaver-somniferum", POPPY),
    ("  PAPAVER SOMNIFERUM  ", POPPY),
    ("papaver", POPPY),
    ("somniferum", POPPY),
    ("digitalis-purpurea", FOXGLOVE),
    ("Digitalis purpurea", FOXGLOVE),
    ("purpurea", FOXGLOVE),
])
def test_the_ways_a_committed_plant_can_be_typed_all_land_on_its_page(typed, where):
    """Each typed name pinned to the page it must reach. Review finding 4: this
    accepted `location in (POPPY, FOXGLOVE)`, which a route redirecting to
    `entries[0]` for every hit would have satisfied six times over."""
    r = client.post("/search", data={"q": typed}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == where


def _claims_in(sentence: str, *claims: str) -> None:
    """Each claim is in this sentence, and none of them is the empty string.

    `_says`'s guard, applied to a composed sentence instead of a page: `"" in x`
    is True for every x, so an emptied constant would make the check pass while
    the sentence said nothing.
    """
    assert sentence, "the sentence under test is empty, so `in` would pass on any claim"
    for claim in claims:
        assert claim, "the claim under test is empty, so `in` would pass on any sentence"
        assert claim in sentence, f"{claim[:40]!r}... is not in the sentence"


def test_the_no_match_sentence_itself_states_all_three_claims():
    """Critical 1 of the Task 14 review, and the ninth of this shape in the repo.

    This was `assert _says(SEARCH_ONLY_COMMITTED, page)` and the same for the
    third claim -- against the WHOLE no-match page. But `PAGE["search_scope"]`
    renders claims 1 and 3 beside the box on every render of `/`, the no-match
    render included, so both assertions were satisfied by the scope note and not
    by the sentence they were written about: with `no_search_match` emitting
    claim 2 alone, both still passed. The duplication is required copy (the box
    must state its reach before anybody types, and the answer must state all
    three), so it is paid for here instead: the composition is asserted against
    the string the function returns, where nothing else can satisfy it.
    """
    sentence = present.no_search_match("opium poppy", ["one-plant", "another-plant"])
    _claims_in(sentence, present.NO_SEARCH_MATCH, present.SEARCH_ONLY_COMMITTED,
               present.SEARCH_NOT_EVIDENCE, present.SEARCH_NEEDS_THE_TIERS,
               present.PLANTS_THAT_DO)
    assert "'opium poppy'" in sentence              # the name it is talking about
    assert "one-plant, another-plant" in sentence   # and what does exist
    assert present.NOTHING_TYPED not in sentence    # something WAS typed


def test_the_blank_box_sentence_states_all_three_claims_too():
    """A blank box is told the same three things, because they are no less true
    of it -- and it is not told that a name matched nothing, because no name was
    submitted to match."""
    sentence = present.no_search_match("   ", ["one-plant"])
    _claims_in(sentence, present.NOTHING_TYPED, present.SEARCH_ONLY_COMMITTED,
               present.SEARCH_NOT_EVIDENCE, present.SEARCH_NEEDS_THE_TIERS,
               present.PLANTS_THAT_DO)
    assert present.NO_SEARCH_MATCH not in sentence
    assert "''" not in sentence


def test_the_several_sentence_names_the_plants_it_matched():
    sentence = present.several_search_matches("papaver", ["Papaver somniferum",
                                                          "Papaver orientale"])
    _claims_in(sentence, present.MATCHED_SEVERAL, "'papaver'",
               "Papaver somniferum, Papaver orientale")


def test_a_name_that_matches_nothing_is_a_200_with_that_whole_sentence(monkeypatch, tmp_path):
    """NOT a 404, and not through the refusal handler. The plant may well exist;
    this build has not run it, and those are different claims -- so the page says
    which one this is, in a sentence that also names what is here.

    The sentence is asserted whole, built with the slugs the route would have
    passed: a template rendering half of it, or rendering the scope note where
    the answer belongs, fails here. Claim 2 is also asserted on its own, because
    it is the one claim nothing else on this page states.
    """
    page = _no_match_search_page(monkeypatch, tmp_path)
    available = [e["slug"] for e in _available()]
    assert available == ["digitalis-purpurea", "papaver-somniferum"]
    assert _says(present.no_search_match("opium poppy", available), page)
    assert _says(present.SEARCH_NOT_EVIDENCE, page)
    assert _says(present.NO_SEARCH_MATCH, page)
    assert _says("'opium poppy'", page)              # the name it is talking about
    # Never a dead end: the plants that do ship are named in the same sentence,
    # the way `unknown_plant` names them, and linked below it.
    assert _says(present.PLANTS_THAT_DO, page)
    assert "papaver-somniferum" in page and "digitalis-purpurea" in page
    # And it is not a refusal: none of the refusal copy is on it.
    assert _does_not_say(present.REFUSALS[404], page)
    assert _does_not_say(present.DEFAULT_REFUSAL, page)


def test_a_blank_box_never_searched_so_it_cannot_have_found_nothing(monkeypatch, tmp_path):
    """"empty" and "none" are different claims. A blank submission reported as
    "no committed result matches ''" would be this build answering a question
    nobody asked."""
    page = _nothing_typed_search_page(monkeypatch, tmp_path)
    assert _says(present.NOTHING_TYPED, page)
    assert _does_not_say(present.NO_SEARCH_MATCH, page)
    # Whole, not claim by claim: claims 1 and 3 are also beside the box, so
    # asserting them alone here would be satisfied by the scope note -- which is
    # Critical 1 of the review, and this is the same defect one page over.
    assert _says(present.no_search_match("   ", [e["slug"] for e in _available()]), page)


def test_a_name_matching_two_committed_plants_is_a_choice_and_never_a_guess(
        monkeypatch, tmp_path):
    page = _several_search_page(monkeypatch, tmp_path)
    assert _says(present.several_search_matches(
        "papaver", ["Papaver orientale", "Papaver somniferum"]), page)
    assert _says(present.MATCHED_SEVERAL, page)
    # Both are offered, each linked to its own page, and neither was chosen.
    assert 'href="/plant/papaver-somniferum"' in page
    assert 'href="/plant/papaver-orientale"' in page
    assert _does_not_say(present.NO_SEARCH_MATCH, page)


def test_a_bookmarked_or_reloaded_search_url_is_sent_back_to_the_box():
    """A 405 would tell a reader their bookmark is "not something this page
    does", when the box is one redirect away."""
    r = client.get("/search", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert INPUT_NAMED_Q.search(client.get("/search").text)


def test_searching_makes_no_network_call_even_with_everything_sabotaged(monkeypatch):
    """The standing method here: name resolution, urllib's opener and HTTP
    connection setup all raise, and the route still answers. An upstream outage
    cannot look like absence of data if the route is incapable of asking."""
    def refuse(*a, **k):
        raise AssertionError("resolving a typed name must not touch the network")

    monkeypatch.setattr("server.chain.fetch",
                        lambda *a, **k: pytest.fail("the page must not fetch"))
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", refuse)
    assert client.post("/search", data={"q": "papaver somniferum"},
                       follow_redirects=False).status_code == 303
    missed = client.post("/search", data={"q": "opium poppy"}, follow_redirects=False)
    assert missed.status_code == 200 and _says(present.SEARCH_NOT_EVIDENCE, missed.text)
    assert client.get("/search", follow_redirects=False).status_code == 303


def test_the_search_route_imports_no_step_and_opens_no_socket():
    """The namespace proof, extended to the module's new import.

    What the route added to app.py is `server.names`, and what that module
    imports is the whole of what the route can reach through it. Both statement
    kinds are collected (review finding 5: the first version read only
    `ImportFrom`, so a plain `import socket` in names.py would have passed it),
    and the near-tautological `server.chain.` prefix check it also carried is
    gone -- `test_the_app_imports_nothing_from_the_chain_that_could_fetch` is the
    real guard on what comes out of chain.py, and it pins the exact four names.
    """
    tree = ast.parse(APP_PY.read_text("utf-8"))
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert "server.names" in modules
    names_tree = ast.parse((ROOT / "server" / "names.py").read_text("utf-8"))
    imported = {node.module for node in ast.walk(names_tree)
                if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(names_tree) if isinstance(node, ast.Import)
                 for alias in node.names}
    assert imported == {"__future__"}


def test_a_submission_this_build_cannot_read_says_that_and_not_nothing_typed():
    """Review finding 3. A body in an encoding this route cannot read is a third
    state: something arrived and was not understood. Reporting it as "no plant
    name was typed" is a claim about the reader, and a false one -- the same rule
    that keeps "no data", "no activity" and "an outage" three claims.

    Unreachable from the shipped form, which posts urlencoded and is pinned to
    that by `test_the_index_template_has_a_form_with_a_text_input_named_q`. This
    is the path a changed enctype would take, and what it would say.
    """
    for label, kwargs in (("json", {"json": {"q": "papaver somniferum"}}),
                          ("multipart", {"files": {"q": ("q.txt", b"papaver somniferum")}}),
                          ("plain text", {"content": b"papaver somniferum",
                                          "headers": {"content-type": "text/plain"}})):
        r = client.post("/search", follow_redirects=False, **kwargs)
        assert r.status_code == 400, label
        assert _says(present.UNREADABLE_SUBMISSION, r.text), label
        assert _does_not_say(present.NOTHING_TYPED, r.text), label
        assert _does_not_say(present.NO_SEARCH_MATCH, r.text), label
        # And it is still a page, with the box on it, not a traceback.
        assert INPUT_NAMED_Q.search(r.text), label
        assert "Traceback" not in r.text, label


@pytest.mark.parametrize("body,content_type,expected", [
    (b"q=papaver+somniferum", "application/x-www-form-urlencoded", "papaver somniferum"),
    (b"q=papaver%20somniferum", "application/x-www-form-urlencoded", "papaver somniferum"),
    (b"q=", "application/x-www-form-urlencoded", ""),
    (b"q=a&q=b", "application/x-www-form-urlencoded", "a"),
    (b"other=1", "application/x-www-form-urlencoded", ""),
    (b"", "application/x-www-form-urlencoded", ""),
    (b'{"q": "papaver"}', "application/json", None),
    (b"q=papaver", "multipart/form-data; boundary=x", None),
    (b"&&&", "application/x-www-form-urlencoded", None),
    (b"q=papaver", "APPLICATION/X-WWW-FORM-URLENCODED; charset=UTF-8", "papaver"),
])
def test_what_each_shape_of_submitted_body_reads_as(body, content_type, expected):
    """The three answers, at the one function that decides between them: a name,
    nothing typed (""), and a body that could not be read (None)."""
    assert _typed_name(body, content_type) == expected


def test_unknown_slug_is_a_helpful_404():
    """Review Focus 2."""
    r = client.get("/plant/does-not-exist")
    assert r.status_code == 404
    assert "papaver-somniferum" in r.text       # names what does exist
    assert "Traceback" not in r.text


def test_a_slug_that_is_not_already_a_slug_never_reaches_the_filesystem():
    """The route reads one directory, and no path it builds can leave it: a name
    that is not already `chain.slug`'s own output is refused before any read."""
    for hostile in ("../pyproject", "../../data/results/papaver-somniferum",
                    "Papaver_somniferum", ""):
        assert _result_path(hostile) is None
    assert client.get("/plant/..%2F..%2Fpyproject").status_code == 404
    assert _result_path("papaver-somniferum") == RESULTS_DIR / "papaver-somniferum.json"


def test_a_stale_schema_in_the_results_directory_refuses_rather_than_half_renders(
        monkeypatch, tmp_path):
    """A schema-1 file has no headlines and no aggregates. The page says so and
    shows nothing, rather than printing blanks where counts belong -- and the
    index still lists the file, because a plant missing without explanation is
    the quiet failure the guard exists to prevent."""
    (tmp_path / "old-plant.json").write_text(
        json.dumps({"schema": "pharmakon/result/1", "compounds": []}), "utf-8")
    monkeypatch.setattr("server.app.RESULTS_DIR", tmp_path)
    listed = client.get("/")
    assert listed.status_code == 200
    assert "old-plant" in listed.text and _says(present.UNREADABLE_RESULT, listed.text)
    refused = client.get("/plant/old-plant")
    assert refused.status_code == 500
    assert "pharmakon/result/1" in refused.text and SCHEMA in refused.text
    assert '<tbody class="compound"' not in refused.text


def test_an_address_the_app_does_not_serve_gets_our_words_not_the_frameworks():
    """Starlette's "Not Found" is a status phrase, not copy anybody wrote."""
    r = client.get("/no-such-page")
    assert r.status_code == 404
    assert _says(present.REFUSALS[404], r.text) and "Not Found" not in r.text


def test_a_mistyped_compound_id_is_told_where_the_compounds_are(poppy):
    """Review I9: `COMPOUNDS_THAT_DO` was asserted nowhere in the suite, so the
    sentence that keeps a refusal from being a dead end could have been deleted
    outright with 357 green. It is also the one refusal that must NOT overstate:
    the plant page links the survivors and names the filtered-out ones without
    linking them, so "every compound is linked" would be the same defect as a
    page that said it."""
    r = client.get(compound_url("CNP0000000.0"))
    assert r.status_code == 404
    assert _says(present.COMPOUNDS_THAT_DO, r.text)
    assert _says(present.NO_SUCH_COMPOUND, r.text)
    # The count, not the list: 366 identifiers in a refusal answers nobody.
    assert _says(f"holds {len(poppy['compounds'])} compounds", r.text)
    assert "survive the filter" in present.COMPOUNDS_THAT_DO


def test_the_static_files_are_served_from_the_repository_not_a_cdn():
    """A blocked CDN must not be able to change what the page says, so there is
    no CDN: every asset is a file in this repository."""
    for path in SCRIPTS + STYLESHEETS:
        assert client.get(f"/static/{path.relative_to(STATIC_DIR).as_posix()}").status_code == 200
    for path in TEMPLATES:
        source = path.read_text("utf-8")
        assert "cdn" not in source.lower()
        # No remote asset of any kind: every src and href is local or a citation
        # inside a view model, never a script or a stylesheet fetched at render.
        assert not re.search(r'(src|rel="stylesheet"[^>]*href)="https?://', source)


def test_every_asset_the_page_loads_is_one_of_the_files_these_guards_read():
    """Review I7, the half that made the injection work.

    The script and style guards are bound by `rglob` now, so any file in
    server/static is held to them -- but app.py mounts the whole directory, and
    nothing said the page loads only files that exist. Both directions:

      every /static/ reference in every template resolves to a file on disk, so
      the page cannot load an asset no guard has read;
      every .js and .css on disk is referenced, so a file cannot sit in the
      mounted directory unloaded, unreferenced and (by the next edit to
      base.html) one line away from being loaded.
    """
    loaded = _assets_loaded_by(TEMPLATES)
    assert loaded, "no template loads any asset: this test would check nothing"
    on_disk = {f"/static/{p.relative_to(STATIC_DIR).as_posix()}"
               for p in SCRIPTS + STYLESHEETS}
    assert loaded == on_disk, (f"templates load {sorted(loaded - on_disk)} which are not "
                               f"files here; {sorted(on_disk - loaded)} are files here that "
                               f"no template loads")
    # And the lists the guards consume are the directory's contents, not a pair of
    # names kept by hand. Walked independently of the module-level definition,
    # because the one mutation that survived this group was exactly that revert:
    # with SCRIPTS = [STATIC_DIR / "app.js"], an injected second .js is invisible
    # to every assertion above -- `loaded` and `on_disk` both come out as the two
    # names and agree with each other while an unread file sits in the mount.
    walked = {p for p in STATIC_DIR.rglob("*") if p.suffix in (".js", ".css")}
    assert set(SCRIPTS) | set(STYLESHEETS) == walked
    # What ships today, named, so adding an asset is a deliberate edit here too.
    assert [p.name for p in SCRIPTS] == ["app.js"]
    assert [p.name for p in STYLESHEETS] == ["app.css"]


def test_an_injected_second_asset_is_caught_by_the_discovery_and_by_the_guards(tmp_path):
    """The reviewer's own injection, proved against copies rather than the repo.

    server/static/extra.js and extra.css, loaded from base.html, passed all 357
    tests. Here the same two files go into a copy of server/static and a copy of
    server/templates, and three things have to report them: the asset discovery
    (the page would load a file no guard had read), the script guard, and the
    style guard. Copies, because a test that wrote into server/static would be
    mutating a shared working tree to prove a point about it.
    """
    static = tmp_path / "static"
    shutil.copytree(STATIC_DIR, static)
    templates = tmp_path / "templates"
    shutil.copytree(TEMPLATE_DIR, templates)
    (static / "extra.js").write_text(
        'document.querySelector(".headline").textContent = "a promising candidate worth '
        'backing"; var q = (0.7).toFixed(0);\n', "utf-8")
    (static / "extra.css").write_text(
        '.name::before { content: "approved: "; }\n'
        'tbody.compound[data-verdict="APPROVED DRUG"] { background: #e8f5e9; }\n'
        '.caveat { display: none; }\n', "utf-8")
    base = templates / "base.html"
    base.write_text(base.read_text("utf-8").replace(
        '<script src="/static/app.js" defer></script>',
        '<script src="/static/app.js" defer></script>\n'
        '<script src="/static/extra.js" defer></script>\n'
        '<link rel="stylesheet" href="/static/extra.css">'), "utf-8")

    # 1. The discovery sees both, so nothing can be loaded unguarded.
    scripts, styles = _assets_in(static, ".js"), _assets_in(static, ".css")
    assert [p.name for p in scripts] == ["app.js", "extra.js"]
    assert [p.name for p in styles] == ["app.css", "extra.css"]
    assert _assets_loaded_by(_templates_in(templates)) == {
        "/static/app.css", "/static/app.js", "/static/extra.css", "/static/extra.js"}
    # 2. And the content guards, now that they are reading them, both object.
    assert _script_violations((static / "extra.js").read_text("utf-8")) != []
    assert _style_violations((static / "extra.css").read_text("utf-8")) != []


def test_a_template_in_a_subdirectory_is_governed_too(tmp_path):
    """M-A3. The glob was not recursive, so templates/partials/bad.html holding
    `<p>prose</p>` and `{% if view.rows|length > 3 %}` passed -- defended in
    depth, since the TAG whitelist rejects `include` and `extends "partials/..."`,
    so it is only reachable from a new route in app.py. `rglob` closes it."""
    directory = tmp_path / "templates"
    shutil.copytree(TEMPLATE_DIR, directory)
    assert _templates_in(directory) == sorted(directory.glob("*.html"))
    (directory / "partials").mkdir()
    (directory / "partials" / "bad.html").write_text(
        "<p>these three are the ones worth a closer look</p>\n"
        "{% if view.rows|length > 3 %}{% endif %}\n", "utf-8")
    found = _templates_in(directory)
    assert [p.name for p in found].count("bad.html") == 1
    assert _template_violations((directory / "partials" / "bad.html").read_text("utf-8")) != []


def test_response_declares_utf8_and_survives_both_encoding_risks():
    """Review Focus 5. Two different risks: the stereo markup the terminal
    truncates mid-descriptor at 24 chars, and the em dash our own headline
    copy puts in every verdict from Task 6 onward."""
    r = client.get(POPPY)
    assert "charset=utf-8" in r.headers["content-type"].lower()
    assert "12~{b}~{S}" in r.text          # markup intact, not cut mid-descriptor
    assert "—" in r.text              # our em dash arrived as an em dash
    assert "â\u0080\u0094" not in r.text   # ...and not as mojibake


def test_rows_carry_filter_attributes_and_no_merged_score(page):
    assert 'data-verdict="APPROVED DRUG"' in page
    assert 'data-evidence="skeleton"' in page
    assert "data-band" not in page               # no invented classification


def test_skeleton_rows_show_a_starred_phase(page):
    assert "4.0*" in page


# ------------------------------------------------------------- no network, ever
def test_page_makes_no_network_calls(monkeypatch):
    monkeypatch.setattr("server.chain.fetch",
                        lambda *a, **k: pytest.fail("the page must not fetch"))
    assert client.get(POPPY).status_code == 200


def test_a_page_renders_with_every_way_out_of_the_process_sabotaged(monkeypatch):
    """Stronger than patching our own fetch(): the layers underneath it.

    An upstream outage must never be able to look like absence of data, and the
    only way to guarantee that is for rendering to be incapable of asking. Name
    resolution, urllib's opener (which is what chain.fetch goes through) and
    HTTP connection setup all raise here, and the page still comes back whole.

    Not `socket.socket.connect` itself: the test client's own event loop opens a
    local socketpair to wake itself up, so patching connect would fail this test
    on the harness rather than on anything the page did.
    """
    def refuse(*a, **k):
        raise AssertionError("rendering a committed result must not touch the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", refuse)
    r = client.get(POPPY)
    assert r.status_code == 200
    assert r.text.count('<tbody class="compound"') == SURVIVORS


def test_the_app_imports_nothing_from_the_chain_that_could_fetch():
    """Proof by namespace rather than by promise: `fetch`, `run_chain` and every
    step function are not reachable from server/app.py at all, so no later edit
    can wire one into a route by accident."""
    source = APP_PY.read_text("utf-8")
    tree = ast.parse(source)
    from_chain = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                  and node.module == "server.chain" for alias in node.names}
    assert from_chain == {"RESULTS_DIR", "SchemaMismatch", "load_result", "slug"}
    plain = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
             for alias in node.names}
    assert plain == {"json"}
    used = _identifiers(source)
    assert not used & {"fetch", "run_chain", "resolve_name", "measured_activity", "verdict",
                       "build_result", "urlopen", "urlretrieve", "requests", "httpx",
                       "socket", "CALLS"}
    assert not {n for n in used if n.startswith("step")}


# ------------------------------------------ nothing composed outside present
# Four guards stood here and each was weaker than its name; a reviewer found
# five plausible edits that passed all of them.
#
#   * prose in title=, aria-label= or alt=, because the prose guard strips tags
#     and so never saw an attribute value -- yet a browser shows a title= on
#     hover and a screen reader reads an aria-label= out loud;
#   * {% for v in view.rows[:20] %} and {% for v in view.rows|reverse %}, a
#     template deciding which compounds exist and in what order they are read;
#   * textContent +=, .append("...") and setAttribute("title", ...) in the
#     script, none of which the old assignment regex matched;
#   * app.css, which had no guard at all, where `content:` writes words onto the
#     page and [data-verdict="APPROVED DRUG"] styles a row by the claim it
#     carries -- colour is a second verdict, and nothing would catch it drifting.
#
# A guard that the first edit somebody would plausibly make walks straight
# through asserts nothing. Each one below is now a whitelist of what is allowed
# rather than a list of what is not, and each is proved by injection: the
# hostile edit is applied to the real file and the guard must report it.
JINJA = r"\{\{.*?\}\}|\{%.*?%\}"
# Attributes a browser shows or a screen reader reads out. Their values are
# words to a reader, so they are held to the same rule as a text node.
SPEAKING_ATTRIBUTE = re.compile(
    r'\b(title|alt|placeholder|label|summary|value|download|content|srcdoc'
    r'|data-[\w-]+|aria-[\w-]+)\s*=\s*"'
    r'([^"]*)"')
# Attributes that hide an element rather than speak. `<p class="caveat" hidden>`
# and `style="display:none"` both defeat the rule that a caveat renders beside
# the verdict, and app.css:18 (`[hidden]{display:none!important}`) makes the
# first one bite while the text stays in the HTML -- so both caveat tests still
# passed. Review I8 rates it the likeliest of the set.
#
# `hidden` cannot be banned outright: the no-match line is rendered hidden by
# the server and unhidden by app.js, and that is the mechanism. So it is a
# whitelist of the exact tags allowed to carry it, which is one. `style` has no
# use in these templates at all.
HIDING_ATTRIBUTE = re.compile(r"\bhidden\b(?!-)|\bstyle\s*=")
HIDING_ALLOWED = ('<p class="no-match" id="no-match" hidden>',)
TAG_TEXT = re.compile(r"<[^>]*>")
COLSPAN = re.compile(r'colspan="([^"]*)"')
# The one literal attribute value in these templates that no reader is ever
# shown: a layout instruction to the browser itself.
NOT_PROSE = {("content", "width=device-width, initial-scale=1")}
PLAIN_LOOKUP = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$")
# What a {% %} tag may say, in full. A whitelist and not a blacklist of `set`
# and `macro`: control flow over a plain lookup, and the one call the markup
# needs. No slice, no filter, no literal, no comparison, no arithmetic -- so a
# template can neither choose which rows a reader sees nor judge a value.
TAG = re.compile(r"""^(?: extends\s+"[\w.]+"
                       | block\s+\w+ | endblock
                       | for\s+\w+(?:\s*,\s*\w+)?\s+in\s+\w+(?:\.\w+)*(?:\.items\(\))? | endfor
                       | (?:if|elif)\s+(?:not\s+)?\w+(?:\.\w+)* | else | endif)$""",
                 re.VERBOSE)


def _template_violations(source: str) -> list[str]:
    """Every way this template could put a word, or a choice, in front of a
    reader that is not the plain placement of a string present.py built."""
    bad = []
    for attr, raw in SPEAKING_ATTRIBUTE.findall(source):
        if (attr, raw) not in NOT_PROSE and re.sub(JINJA, "", raw, flags=re.DOTALL).strip():
            bad.append(f'prose in an attribute a reader is shown: {attr}="{raw}"')
    for tag in TAG_TEXT.findall(source):
        if HIDING_ATTRIBUTE.search(tag) and tag not in HIDING_ALLOWED:
            bad.append(f"hides an element a reader must see: {tag!r}")
    # A column count is a number about the data, and the template may not decide
    # one (review I7a). A literal that is correct today is indistinguishable
    # from a derived one by looking at the page, so this is checked structurally
    # or not at all: every colspan must be a lookup.
    for value in COLSPAN.findall(source):
        if "{{" not in value:
            bad.append(f"counts columns in the markup: colspan=\"{value}\"")
    text = re.sub(r"<[^>]*>", "", re.sub(JINJA, "", source, flags=re.DOTALL), flags=re.DOTALL)
    if text.strip():
        bad.append(f"prose outside a tag: {' '.join(text.split())[:60]!r}")
    for expression in re.findall(r"\{\{(.*?)\}\}", source, flags=re.DOTALL):
        if not PLAIN_LOOKUP.match(expression.strip()):
            bad.append(f"placed expression is not a plain lookup: {expression.strip()!r}")
    for tag in re.findall(r"\{%(.*?)%\}", source, flags=re.DOTALL):
        if not TAG.match(tag.strip()):
            bad.append(f"tag is more than control flow over a lookup: {tag.strip()!r}")
    return bad


@pytest.mark.parametrize("path", TEMPLATES, ids=[p.name for p in TEMPLATES])
def test_a_template_places_present_s_strings_and_decides_nothing(path):
    """Every word a reader reads came from present.py, and the template chose
    neither which rows to show nor what order to read them in."""
    assert _template_violations(path.read_text("utf-8")) == []


# Each of these is an edit somebody could make in good faith; the first three
# passed all four of the old guards.
TEMPLATE_INJECTIONS = [
    '<span title="a promising lead">{{ view.header.query }}</span>',
    '<img alt="an approved drug" src="/static/mark.png">',
    '<button aria-label="show only the weak ones">{{ page.any }}</button>',
    '<td value="probably inactive">{{ page.any }}</td>',
    "{% for v in view.rows[:20] %}{% endfor %}",
    "{% for v in view.rows|reverse %}{% endfor %}",
    "{% for v in view.rows|sort(attribute='activity.records') %}{% endfor %}",
    "{% set promising = view.rows %}",
    "{{ view.rows|length }}",
    '{% if v.drug_likeness.qed > 0.5 %}{% endif %}',
    '{% if v.verdict.verdict == "APPROVED DRUG" %}{% endif %}',
    "{{ v.activity.records|length }} records",
    "<p>these three are the ones worth a closer look</p>",
    # Review I8, the template half: the text stays in the HTML, so both caveat
    # tests pass while a reader is shown nothing.
    '<p class="caveat" hidden>{{ c }}</p>',
    '<p class="caveat" style="display:none">{{ c }}</p>',
    '<p class="note" hidden>{{ view.sort_note }}</p>',
    '<div style="visibility:hidden">{{ view.phase_note }}</div>',
    # M-A4: srcdoc was absent from SPEAKING_ATTRIBUTE and the prose check strips
    # tags whole, so the sentence reached a reader inside an iframe.
    '<iframe srcdoc="a promising lead"></iframe>',
    '<tbody data-verdict="a promising lead">{{ page.any }}</tbody>',
    # I7a: a column count written in the markup, which is what shipped.
    '<th colspan="5" scope="colgroup">{{ page.any }}</th>',
    '<td colspan="10">{{ page.any }}</td>',
]


@pytest.mark.parametrize("injection", TEMPLATE_INJECTIONS)
def test_the_template_guard_catches_each_way_round_it(injection):
    """Proof by injection, as for the repr shapes: the hostile edit goes into the
    real template and the guard has to name it."""
    source = (TEMPLATE_DIR / "plant.html").read_text("utf-8")
    assert _template_violations(source) == []
    assert _template_violations(source + injection), injection


# ----------------------------------- the route table, against the spec's own
# The assertion whose absence let a page with no search box ship.
#
# The spec's route table has defined `GET /` as "search box; lists the plants
# that ship ready" and `POST /search` since approval. The second half of that
# line was built, the first half was not, no task in the plan deferred it, and
# 437 tests and twenty reviews passed over it -- because nothing in the suite
# ever read the route table. A guard on how a route behaves cannot notice a
# route that does not exist.
#
# So: every route the spec names is either registered on `app` or listed below
# as deliberately deferred, with the spec line that defers it. A route that is
# neither fails this test, which is what a missing search box should have done.
SPEC = ROOT / "docs" / "superpowers" / "specs" / "2026-12-07-pharmakon-live-search-design.md"
SPEC_ROUTE = re.compile(r"^(GET|POST)\s+(\S+)", re.MULTILINE)

# Deferred to a later plan, each with the new spec's own line for the route and
# its build-order row (spec:460-465) for the plan that owns it. Plan 3
# (`compound-live`) is the first to run the chain inside the server, plan 4
# (`plant-names`) adds the alias table and tiers 2-3, plan 5 (`plant-jobs`) adds
# the job machinery; `/` must not touch the network, and every route here needs it.
DEFERRED = {
    ("GET", "/compound"):
        "spec:439 a compound from disk if known, else live via ChEMBL; plan 3 "
        "`compound-live` (spec:462)",
    ("POST", "/keep"):
        "spec:446 keep a live result; plan 3 `compound-live` (spec:462)",
    ("POST", "/discard"):
        "spec:447 delete a kept or temporary result; plan 3 `compound-live` (spec:462)",
    ("GET", "/kept/{}"):
        "spec:448 a kept result, plant or compound; plan 3 `compound-live` (spec:462)",
    ("GET", "/disambiguate"):
        "spec:438 candidate list when a name matches several; tiers 2-3 are plan 4 "
        "`plant-names` (spec:463)",
    ("POST", "/run"):
        "spec:440 starts a plant run and returns a job id; plan 5 `plant-jobs` (spec:464)",
    ("GET", "/run/{}"):
        "spec:441 the job page, its status and database sequence; plan 5 `plant-jobs` "
        "(spec:464)",
    ("GET", "/events/{}"):
        "spec:442 live progress stream for the job page; plan 5 `plant-jobs` (spec:464)",
    ("POST", "/run/{}/confirm"):
        "spec:443 pass the cost gate; plan 5 `plant-jobs` (spec:464)",
    ("POST", "/run/{}/cancel"):
        "spec:444 cancel a job; plan 5 `plant-jobs` (spec:464)",
    ("GET", "/runs"):
        "spec:445 every job, newest first; plan 5 `plant-jobs` (spec:464)",
}


def _shape(method: str, path: str) -> tuple[str, str]:
    """One route as the pair this test compares.

    The spec writes `{slug}` and `{cid}` where app.py writes `{name}` and
    `{identifier}`, and it writes the query string a route reads (`?q=`) where a
    framework sees only a path. Neither difference is a missing route, so both
    are normalised away; the method and the shape of the path are what is left,
    and they are what "this route exists" means.
    """
    path = path.split("?")[0].rstrip("*")
    path = re.sub(r"\{[^}]*\}", "{}", path)
    return method.upper(), ("/" + path.strip("/")) if path.strip("/") else "/"


def _registered() -> set[tuple[str, str]]:
    """Every route this app serves, including the mounted static directory."""
    out = set()
    for route in app.routes:
        methods = getattr(route, "methods", None)
        # A Mount has no methods and answers GET, which is what /static/* is.
        for method in sorted(methods or ["GET"]):
            out.add(_shape(method, route.path))
    return out


def _spec_routes() -> list[tuple[str, str]]:
    block = re.search(r"### Routes\s*\n+```\n(.*?)\n```", SPEC.read_text("utf-8"), re.DOTALL)
    assert block, "the spec's route table could not be found, so this test reads nothing"
    return [_shape(m.group(1), m.group(2)) for m in SPEC_ROUTE.finditer(block.group(1))]


def _unaccounted_for(routes: list[tuple[str, str]]) -> list[tuple[str, str]]:
    registered = _registered()
    return [r for r in routes if r not in registered and r not in DEFERRED]


def test_every_route_the_spec_names_is_built_or_declared_deferred():
    routes = _spec_routes()
    assert len(routes) == 16, f"read {len(routes)} routes; the spec table is expected to hold 16"
    assert ("GET", "/") in routes and ("POST", "/search") in routes
    assert _unaccounted_for(routes) == []


def test_the_routes_this_build_serves_are_the_ones_the_spec_names():
    """Both directions. The table is the agreement, so a route served here that
    the spec does not name is as much a drift as one it names and nobody built --
    and `GET /search`, which the table does not list, is the one exception: it
    exists so a reloaded POST URL is a redirect rather than a 405."""
    extra = _registered() - set(_spec_routes()) - {("GET", "/search")}
    assert extra == set(), f"{sorted(extra)} are served and the spec names none of them"


def test_the_deferred_set_holds_nothing_that_is_already_built():
    """A deferral that outlived the work it deferred would make this test read as
    a check while accounting for a route that exists."""
    built = _registered() & set(DEFERRED)
    assert built == set(), f"{sorted(built)} are registered and still declared deferred"
    for route, why in DEFERRED.items():
        assert "spec:" in why and why.strip(), f"{route} is deferred with no spec line"


def test_a_route_neither_built_nor_deferred_fails_this_test():
    """The proof it can fail, without editing the spec: the checker is handed a
    route table with one more line in it, which is exactly the shape the real
    defect had -- `POST /search` named in the table and registered nowhere."""
    assert _unaccounted_for([("POST", "/search")]) == []
    assert _unaccounted_for([("POST", "/undo")]) == [("POST", "/undo")]
    assert _unaccounted_for(_spec_routes() + [("GET", "/plants")]) == [("GET", "/plants")]
    # And the one that actually shipped: with POST /search unregistered, the
    # table's own line is unaccounted for.
    assert ("POST", "/search") in _spec_routes()


# --------------------------------------------- the lint that was never selected
PYPROJECT = (ROOT / "pyproject.toml").read_text("utf-8")
LINE_LIMIT = int(re.search(r"^line-length = (\d+)$", PYPROJECT, flags=re.MULTILINE).group(1))
# Every Python file this repository ships, which is what the constraint is about
# -- not the files one tool happened to be pointed at.
SOURCE_FILES = sorted(p for p in ROOT.rglob("*.py")
                      if not {".venv", "__pycache__", ".git", "build", "dist"} & set(p.parts))


def test_no_source_line_is_longer_than_the_configured_limit():
    """Review I10. `line-length = 100` was declared in pyproject.toml and never
    enforced, because E501 was not among the rules this config selects. So "ruff
    clean" was cited as proof of the constraint through 61 commits while six
    lines over 100 shipped -- a gate cited as proof that does not check the
    thing, which is the pattern the whole branch exists to catch, in miniature.
    All six arrived in `e38216c`, inside this branch. (The review attributes it
    to ruff's four-prefix default selection; measured, this config already
    enabled 408 rules and E501 simply was not one of them. See pyproject.toml.)

    Two halves, because selecting the rule fixes it only while somebody keeps
    running ruff: E501 must be selected, AND the suite measures the lines itself
    so the constraint holds whether or not a linter was run.
    """
    assert LINE_LIMIT == 100
    assert len(SOURCE_FILES) >= 8, "found almost no source files, so this checks nothing"
    over = [f"{p.relative_to(ROOT).as_posix()}:{i} ({len(line)} chars)"
            for p in SOURCE_FILES
            for i, line in enumerate(p.read_text("utf-8").splitlines(), start=1)
            if len(line) > LINE_LIMIT]
    assert over == [], f"{len(over)} lines over {LINE_LIMIT}: {over}"
    # And the rule really is selected, so `ruff check` is proof of it again.
    selected = re.search(r"^extend-select = \[([^\]]*)\]", PYPROJECT, flags=re.MULTILINE)
    assert selected is not None, "nothing is extend-selected, so E501 cannot be"
    assert '"E501"' in selected.group(1)


def test_undefined_is_strict_so_a_blank_can_never_stand_in_for_a_number():
    """Jinja's default renders a missing field as the empty string. A blank where
    a count belongs is the failure this whole tool is written against."""
    assert templates.env.undefined is StrictUndefined


# Writing text, building a node to hold text, or formatting a number: three
# names for the same forbidden thing, and the old guard caught only the first of
# them, only when written with a bare `=`.
FORBIDDEN_JS = ("innerHTML", "outerHTML", "insertAdjacentHTML", "insertAdjacentText",
                "document.write", "createElement", "createTextNode", "createComment",
                "appendChild", "insertBefore", "replaceChild", "replaceChildren", "cloneNode",
                ".append(", ".prepend(", ".before(", ".after(", "setAttribute",
                "toFixed", "toPrecision", "toLocaleString", "Intl.", "Math.",
                "fetch(", "XMLHttpRequest", "localStorage", "sessionStorage",
                "alert(", "eval(", "new Function",
                # Review I12. Each of these was MISSED and each puts arbitrary
                # reader-visible text, or a second verdict, onto the page:
                #   Object.assign(el, {textContent: ...})  text, indirectly
                #   setHTMLUnsafe                          markup, by its own name
                #   classList / className                  a class name, which
                #     composes with a CSS rule the style guard also missed into
                #     colour-as-a-second-verdict out of two edits neither guard
                #     saw -- the exact thing the style guard exists for
                #   .style                                 hiding or restyling a
                #     row without the `hidden` the whole file is limited to
                #   .remove(                               deletes a row instead
                #     of hiding it, so the "no row matches this filter"
                #     disclosure never fires (M-A5)
                #   padStart / padEnd                      formats a number past
                #     the toFixed/toPrecision/Intl ban (M-A5)
                # app.js uses none of them, so each is a flat ban rather than a
                # whitelist: there is no legitimate name to carve out.
                "Object.assign", "setHTMLUnsafe", "classList", "className",
                ".style", ".remove(", "padStart", "padEnd")
# An assignment to anything a reader can read, by `=` or by `+=`, written either
# as a dotted property or through a bracketed string. `hidden` and `dataset` are
# in neither form on purpose: hiding a row is this file's whole job, and reading
# a data attribute is the whole mechanism.
#
# The bracketed form is review I12's sharpest finding: `el["textContent"] = x`
# and `var k = "textContent"; el[k] = x` both walked through a guard whose
# entire purpose is to stop arbitrary text reaching the page. The indirect form
# is closed by the second pattern -- a bare string literal naming one of these
# properties has no other use in this file.
JS_PROPERTIES = (r"textContent|innerText|outerText|nodeValue|innerHTML|value|title"
                 r"|alt|label|placeholder|src|href")
JS_WRITE = re.compile(rf"\b({JS_PROPERTIES})\s*\+?=[^=]")
JS_BRACKET_WRITE = re.compile(rf"""\[\s*["']({JS_PROPERTIES})["']\s*\]""")
JS_PROPERTY_NAMED = re.compile(rf"""["']({JS_PROPERTIES})["']""")
# Every string literal in the file, one at a time, because a pattern that
# allowed itself to run from one literal into the next would report the code
# between them and find a sentence in every file.
JS_STRING = re.compile(r"\"([^\"\\\n]*)\"|'([^'\\\n]*)'")


def _script_violations(source: str) -> list[str]:
    source = _without_comments(source)
    bad = [f"forbidden: {f}" for f in FORBIDDEN_JS if f in source]
    bad += [f"writes text: {m.group(0)!r}" for m in JS_WRITE.finditer(source)]
    bad += [f"writes text through a bracket: {m.group(0)!r}"
            for m in JS_BRACKET_WRITE.finditer(source)]
    bad += [f"names a property a reader can read: {m.group(0)!r}"
            for m in JS_PROPERTY_NAMED.finditer(source)]
    for m in JS_STRING.finditer(source):
        literal = m.group(1) if m.group(1) is not None else m.group(2)
        # A string with a space in it is a sentence, not a selector or an event
        # name. "use strict" is the one exception and no reader is shown it.
        if " " in literal and literal != "use strict":
            bad.append(f"holds a sentence: {literal!r}")
    return bad


def test_the_script_only_shows_and_hides():
    """The page's one anti-goal in JavaScript is a second implementation of the
    verdict rules. A file that cannot write text, cannot build a node to hold
    text, cannot format a number and cannot hold a sentence cannot hold one."""
    for path in SCRIPTS:
        assert _script_violations(path.read_text("utf-8")) == [], path.name


SCRIPT_INJECTIONS = [
    'cell.textContent += " (weak)";',
    'cell.append("weak evidence");',
    'cell.setAttribute("title", "weak evidence");',
    'cell.innerHTML = name;',
    'var shown = document.createElement("span");',
    'var q = (0.7).toFixed(2);',
    'alert("no rows match this filter");',
    'row.title = "promising";',
    'var note = "this one looks promising";',
    # Review I12's own table, every row of it. Each of these was MISSED.
    'el["textContent"] = "weak";',
    "el['innerHTML'] = m;",
    'var k = "textContent"; el[k] = "weak";',
    'Object.assign(el, {textContent: "weak"});',
    'el.setHTMLUnsafe(m);',
    'group.classList.add("promising");',
    'group.className = "promising";',
    'group.style.display = "none";',
    'group.remove();',
    'var n = String(5).padStart(5);',
]


@pytest.mark.parametrize("injection", SCRIPT_INJECTIONS)
def test_the_script_guard_catches_each_way_round_it(injection):
    source = APP_JS.read_text("utf-8")
    assert _script_violations(source) == []
    assert _script_violations(source + "\n" + injection), injection


# The stylesheet had no guard at all. Two things a stylesheet can do that no
# other file here is allowed to: write words onto the page with `content:`, and
# say what a verdict means by styling the attribute that carries it.
CSS_CONTENT = re.compile(r"(?:^|[\s;{])content\s*:")
CSS_CLAIM = re.compile(r"\[\s*data-[\w-]+\s*[~^$*|]?=")

# Review I8, and the half of ruling `:1496` I would not ship either.
#
# `_style_violations` forbade writing words and styling by verdict. It did not
# forbid HIDING, and the two tests that assert a caveat renders beside the
# verdict both check that the caveat STRING is present in the HTML -- which a
# `display:none` element satisfies. So `.caveat { display: none }` defeated the
# headline rule in a STRONGER form than the one guarded against: not "only
# behind a click" but not shown at all, with nothing in the suite noticing.
# `.note { display: none }` does the same to REQUIRED_ON_THE_PAGE wholesale --
# the provenance line, SORT_NOTE, the phase legend and the filter note are all
# `class="note"`, and the six furniture assertions plus their deletion proofs
# establish that the assertion is wired to the template while being blind to
# whether the box renders.
#
# The classes that carry a claim a reader must see. Taken from the templates'
# own class names; `gloss` and `because` are here because they qualify a verdict
# too, and `tally` because it is the only place the page states a distribution.
SPEAKING_CLASSES = ("caveat", "headline", "sentence", "note", "state", "no-match",
                    "refused", "tally", "gloss", "because", "unreadable", "meta")
CSS_SELECTOR_TOUCHES = re.compile(r"\.(" + "|".join(SPEAKING_CLASSES) + r")\b")
# Properties with no honest use in a rule that touches one of those classes.
# `display` is NOT banned outright -- `.headline { display: flex }` is real
# layout -- so it is banned by VALUE, and the same for the size properties,
# because `.note { font-size: 0.85rem }` is real too and `font-size: 0` is not.
CSS_HIDING_PROPERTY = re.compile(
    r"\b(visibility|clip-path|clip|content-visibility|text-indent)\s*:\s*([^;}]+)")
CSS_HIDING_VALUE = {
    "display": re.compile(r"^\s*none\s*$"),
    "opacity": re.compile(r"^\s*(0|0?\.0+|0%)\s*$"),
    "max-height": re.compile(r"^\s*0\w*\s*$"),
    "max-width": re.compile(r"^\s*0\w*\s*$"),
    "height": re.compile(r"^\s*0\w*\s*$"),
    "width": re.compile(r"^\s*0\w*\s*$"),
    "font-size": re.compile(r"^\s*0\w*\s*$"),
    "line-height": re.compile(r"^\s*0\w*\s*$"),
    "transform": re.compile(r"scale(3d)?\(\s*0"),
}
CSS_DECLARATION = re.compile(r"([-\w]+)\s*:\s*([^;}]+)")
# A rule, as selector plus body. Comments are stripped before this runs.
CSS_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
# A positional highlight singles out a row by where it sits, which is the ranking
# SORT_NOTE denies the order is. `even` and `odd` are a zebra stripe over every
# row and say nothing about any one of them; a number or an An+B form picks one.
CSS_POSITION = re.compile(r":nth-(?:child|of-type|last-child|last-of-type)\(\s*([^)]*)\)")


def _style_violations(source: str) -> list[str]:
    source = _without_comments(source)
    bad = [f"writes text onto the page: {m.group(0)!r}" for m in CSS_CONTENT.finditer(source)]
    bad += [f"styles a row by the claim it carries: {m.group(0)!r}"
            for m in CSS_CLAIM.finditer(source)]
    bad += [f"picks a row out by its position: {m.group(0)!r}"
            for m in CSS_POSITION.finditer(source)
            if m.group(1).strip() not in ("even", "odd")]
    for selector, body in CSS_RULE.findall(source):
        if not CSS_SELECTOR_TOUCHES.search(selector):
            continue
        where = " ".join(selector.split())
        for m in CSS_HIDING_PROPERTY.finditer(body):
            bad.append(f"hides a sentence a reader must see: {where} {{ {m.group(0)} }}")
        for prop, value in CSS_DECLARATION.findall(body):
            pattern = CSS_HIDING_VALUE.get(prop.strip().lower())
            if pattern is not None and pattern.search(value.replace("!important", "")):
                bad.append(f"hides a sentence a reader must see: {where} "
                           f"{{ {prop}: {value.strip()} }}")
    return bad


def test_the_stylesheet_writes_no_words_and_judges_no_row():
    """Colour applied by verdict is a second verdict: it would be read as one,
    it would be written here rather than in present.py, and nothing would catch
    it drifting from the Python. [hidden] is the one attribute this file selects
    on, and it carries no value -- and no rule here may hide a sentence that has
    to be read."""
    for path in STYLESHEETS:
        assert _style_violations(path.read_text("utf-8")) == [], path.name


STYLE_INJECTIONS = [
    '.caveat::after { content: " (probably fine)"; }',
    'tbody.compound[data-verdict="APPROVED DRUG"] { background: #e8f5e9; }',
    '[data-measured="no"] .headline { opacity: 0.5; }',
    'tbody[data-verdict^="APPROVED"] td { font-weight: 700; }',
    '.name::before { content: "* "; }',
    # Review I8's own list. Every one of these was MISSED, and the first is the
    # likeliest edit anybody would make.
    '.caveat { display: none; }',
    '.caveat { display: none !important; }',
    '.note { display: none; }',
    '.tally { visibility: hidden; }',
    '.state { opacity: 0; }',
    '.no-match { font-size: 0; }',
    '.refused { max-height: 0; overflow: hidden; }',
    '.sentence { text-indent: -9999px; }',
    '.headline .gloss { clip-path: inset(50%); }',
    '.because { transform: scale(0); }',
    '.note { content-visibility: hidden; }',
    'tbody.compound:nth-of-type(1) { background: gold; }',
    'tbody.compound:nth-child(3) td { font-weight: 700; }',
]


@pytest.mark.parametrize("injection", STYLE_INJECTIONS)
def test_the_stylesheet_guard_catches_each_way_round_it(injection):
    source = APP_CSS.read_text("utf-8")
    assert _style_violations(source) == []
    assert _style_violations(source + "\n" + injection), injection


def test_the_stylesheet_guard_still_allows_the_layout_the_page_actually_needs():
    """The other direction, so the hiding ban is not a ban on CSS.

    A guard that rejected `.headline { display: flex }` or
    `.note { font-size: 0.85rem }` would have to be switched off, which is worse
    than not having it. These are the real rules in app.css, abbreviated.
    """
    for allowed in ('.headline { display: flex; flex-wrap: wrap; }',
                    '.note, .meta { font-size: 0.85rem; max-width: 100ch; }',
                    '.caveat .label { font-size: 0.72rem; letter-spacing: 0.08em; }',
                    '[hidden] { display: none !important; }',
                    '.filters .note { flex: 1 1 100%; margin: 0; }',
                    'tbody.compound:nth-of-type(even) .numbers { background: #eee; }',
                    '.state { font-weight: 600; }'):
        assert _style_violations(allowed) == [], allowed


# -------------------------------------- and the honesty furniture must be there
# Everything above forbids. Nothing above requires, and the honesty rules are
# requirements. A reviewer mutation-tested the templates and found that
# `{% if not view.phase_note %}` is grammar-legal: it deletes the provenance
# line and the phase legend, and all 287 tests still passed.
#
# Those are the two a reader is least able to do without. The provenance line is
# what stops a committed result reading as a live query, and the legend is what
# stops "4*" reading as "this compound is an approved drug", which is the most
# consequential misreading this page can produce. A guard on how text is
# composed cannot protect text that has to be there at all.
#
# So: the sentence itself, found in the rendered HTML -- not an element that
# could be emptied, and not a class name. Each one is proved the way the
# injections were, by deleting it from the template and rendering again through
# the real route.
REQUIRED_ON_THE_PAGE = (
    ("provenance", present.FILE_SOURCE),
    ("verdict preamble", present.VERDICT_PREAMBLE),
    ("two columns, never combined", present.TABLE_TITLE),
    ("sort order", present.SORT_NOTE),
    ("phase legend", present.PHASE_NOTE),
    ("filter note", present.PAGE["filter_note"]),
)
# The line of plant.html that carries each, for the deletion proofs.
CARRIED_BY = {
    "provenance": '  <p class="note">{{ view.header.provenance }}</p>\n',
    "verdict preamble": "  <p>{{ view.verdicts.paragraph }}</p>\n",
    "two columns, never combined": "  <h2>{{ view.table.title }}</h2>\n",
    "sort order": '  <p class="note">{{ view.sort_note }}</p>\n',
    "phase legend": '  <p class="note">{{ view.phase_note }}</p>\n',
    "filter note": '    <p class="note">{{ page.filter_note }}</p>\n',
}


def _absent(html: str) -> list[str]:
    return [name for name, text in REQUIRED_ON_THE_PAGE if as_rendered(text) not in html]


def test_the_page_carries_every_piece_of_its_honesty_furniture(page):
    """Not "an element with this class exists": the words themselves."""
    assert _absent(page) == []


def test_the_second_plant_s_page_carries_the_same_furniture():
    """The furniture is the page's, not poppy's.

    Every sentence in REQUIRED_ON_THE_PAGE was chosen while reading one plant's
    output, and a guard that only ever ran against that plant proves the page
    renders poppy honestly, not that it renders honestly. Foxglove is the first
    evidence of the second: its numbers are its own committed file's and they
    are nothing like poppy's -- 179 survivors of 217, and 19 SKELETON HAS
    MEASURED ACTIVITY rows against poppy's 13.

    This docstring claimed foxglove "carries a row shape poppy has none of: nine
    compounds whose verdict is an outage" (review M7). It had none since 5a8d80b
    -- the re-run found UniChem up and answered all nine -- so the one place in
    the suite telling a future reader that the committed data demonstrates the
    cardinal rule was telling them something untrue. No committed row
    demonstrates the outage path; it is pinned by tests, which is where it
    belongs.
    """
    html = client.get(FOXGLOVE).text
    assert _absent(html) == []


def _page_with_template_edited(tmp_path, monkeypatch, old: str, new: str,
                               template: str = "plant.html", url: str = POPPY) -> str:
    """The real route and the real view, with one edit to one template.

    The templates are copied so the repository's own are never touched, and the
    app's `templates` is swapped for one reading the copy.
    """
    directory = tmp_path / "templates"
    shutil.copytree(TEMPLATE_DIR, directory, dirs_exist_ok=True)
    target = directory / template
    source = target.read_text("utf-8")
    assert old in source, f"{template} no longer contains {old!r}"
    target.write_text(source.replace(old, new), "utf-8")
    mutated = Jinja2Templates(directory=directory)
    mutated.env.undefined = StrictUndefined
    monkeypatch.setattr("server.app.templates", mutated)
    response = client.get(url)
    assert response.status_code == 200
    return response.text


@pytest.mark.parametrize("name", list(CARRIED_BY))
def test_deleting_any_piece_of_the_furniture_is_caught(tmp_path, monkeypatch, name):
    """Exactly that piece, and nothing else, goes missing: this fails if the
    assertion is really pinning something else on the page."""
    html = _page_with_template_edited(tmp_path, monkeypatch, CARRIED_BY[name], "")
    assert _absent(html) == [name]


def test_the_mutation_that_passed_287_tests_is_caught(tmp_path, monkeypatch):
    """The reviewer's own edit, verbatim in form: a grammar-legal condition that
    is never true, which silently removes the provenance line and the phase
    legend while every guard above still passes."""
    html = _page_with_template_edited(
        tmp_path, monkeypatch,
        CARRIED_BY["provenance"],
        "{% if not view.phase_note %}" + CARRIED_BY["provenance"] + "{% endif %}")
    assert _absent(html) == ["provenance"]
    html = _page_with_template_edited(
        tmp_path, monkeypatch,
        CARRIED_BY["phase legend"],
        "{% if not view.phase_note %}" + CARRIED_BY["phase legend"] + "{% endif %}")
    assert _absent(html) == ["phase legend"]


# ------------------------------------------------------ the honesty rules, in HTML
def test_every_row_shows_its_verdict_and_headline(poppy, page):
    """Not the top 20: every row. The columns are numbers; the headline is the
    line that says what they amount to."""
    rows = present.plant_view(poppy)["rows"]
    assert len(rows) == SURVIVORS
    for v in rows:
        assert as_rendered(v["verdict"]["headline"]) in page


def test_every_caveat_renders_beside_the_verdict_and_not_only_behind_a_click(
        poppy, outside_details):
    """A caveat qualifies the verdict, so it is not evidence and it does not
    belong in the collapsible block. Checked by deleting every <details> from the
    response and requiring all 94 rows' caveats to still be there."""
    rows = [v for v in present.plant_view(poppy)["rows"] if v["verdict"]["caveats_beside"]]
    assert len(rows) == WITH_CAVEATS
    for v in rows:
        for caveat in v["verdict"]["caveats_beside"]:
            assert as_rendered(caveat) in outside_details
        assert as_rendered(v["verdict"]["headline"]) in outside_details


def test_a_family_mark_shows_even_where_the_compound_s_own_evidence_is_strong(
        poppy, outside_details):
    """The caveat that would be quietly dropped first if any were: a compound
    whose skeleton family already contains an approved drug is marked even where
    its own measured evidence is strong."""
    rows = present.plant_view(poppy)["rows"]
    marked = [v for v in rows
              if any("NOT a new lead" in c for c in v["verdict"]["caveats_beside"])]
    assert len(marked) == FAMILY_MARKED
    strong = [v for v in marked if v["verdict"]["verdict"] in
              ("APPROVED DRUG", "MEASURED ACTIVITY, NOT A DRUG")]
    assert len(strong) == STRONG_AND_MARKED
    for v in marked:
        assert as_rendered(next(c for c in v["verdict"]["caveats_beside"]
                                if "NOT a new lead" in c)) in outside_details

    # MEASURED, NOT ACTIVE's four family rows, named rather than counted. This
    # branch used to soften the mark into "may be a less active relative of it",
    # and because that sentence still named the drug, every family-mark test in
    # the suite passed on it. So these assert the literal wording, and that the
    # weaker reading sits after the mark rather than in place of it.
    by_id = {v["identifier"]: v for v in rows}
    for identifier in MEASURED_NOT_ACTIVE_FAMILY:
        v = by_id[identifier]["verdict"]
        assert v["verdict"] == "MEASURED, NOT ACTIVE", identifier
        beside = v["caveats_beside"]
        mark = [c for c in beside if c.startswith("NOT a new lead: ")]
        weaker = [c for c in beside if "may be a less active relative of" in c]
        assert len(mark) == 1 and len(weaker) == 1, (identifier, beside)
        assert beside.index(mark[0]) < beside.index(weaker[0]), identifier
        assert as_rendered(mark[0]) in outside_details, identifier
        assert as_rendered(weaker[0]) in outside_details, identifier
        # Neither sentence claims the compound looked active.
        assert "apparent activity" not in mark[0] + weaker[0], identifier
    # One of the four is also a row the new gate moved out of the artifact verdict,
    # so it carries the mark, the weaker reading and the demoted signal, in that
    # order and all three beside the verdict.
    #
    # Indices via next(), not two index LISTS compared with `<`. That is what this
    # was, and `[] < [3]` is True, so it passed when the mark was absent
    # altogether -- the one failure it exists to catch. next() with no default
    # raises StopIteration instead, so each sentence must be present to be
    # ordered. Proved by deleting the mark from chain.py and watching this fail.
    # PRECURSOR TO A KNOWN DRUG's five, likewise named. This branch returned
    # above the unconditional mark, so not one precursor row in either plant
    # carried it -- 8 rows, invisible to all 357 tests, because every family test
    # either named the rows it expected or enumerated a population that excluded
    # this branch. The mark comes FIRST here, before the shared-skeleton caveat,
    # as it does on every other verdict that carries one.
    for identifier in PRECURSOR_FAMILY:
        v = by_id[identifier]["verdict"]
        assert v["verdict"] == "PRECURSOR TO A KNOWN DRUG", identifier
        beside = v["caveats_beside"]
        at_mark = next(i for i, c in enumerate(beside) if c.startswith("NOT a new lead: "))
        at_shared = next(i for i, c in enumerate(beside) if c.startswith("shared skeleton is "))
        assert at_mark < at_shared, (identifier, beside)
        assert as_rendered(beside[at_mark]) in outside_details, identifier

    moved = by_id[MOVED_BY_THE_GATE]["verdict"]["caveats_beside"]
    at_mark = next(i for i, c in enumerate(moved) if c.startswith("NOT a new lead: "))
    at_weaker = next(i for i, c in enumerate(moved) if "may be a less active relative of" in c)
    at_signal = next(i for i, c in enumerate(moved) if c.startswith("recorded, not applied; "))
    assert at_mark < at_weaker < at_signal, moved


def test_the_two_columns_sit_under_separate_heading_groups(page):
    """Three column groups, and no fourth holding a figure made out of two of
    them. The headings themselves say where each column's numbers came from."""
    groups = re.search(r'<tr class="groups">(.*?)</tr>', page, flags=re.DOTALL).group(1)
    assert groups.count("<th") == 3
    assert as_rendered(present.DRUG_LIKENESS_HEADING) in groups
    assert as_rendered(present.ACTIVITY_HEADING) in groups
    assert re.search(r'(data-|class=")[^"]*(score|band|grade|rank)', page) is None


def test_no_column_count_is_decided_in_the_markup(poppy, page):
    """Review I7a. `colspan="2"`, `"5"`, `"3"` and `"10"` were hand-written in
    plant.html, duplicating len(present.DRUG_LIKENESS_COLUMNS), and
    `grep colspan tests/` returned nothing.

    chain.py derives the terminal's column width from that same constant by
    arithmetic, explicitly so no number is kept in step by hand; the page did
    not. Add or drop one drug-likeness column and the two group headings spanned
    the wrong cells, which silently breaks the visible seam that stops "computed
    from structure" and "measured activity" reading as one block.

    Every assertion here ties a number in the RENDERED markup to the column
    tuples, or to the cells the markup itself holds -- never `column_spans()` to
    `column_spans()`. An expectation read from the function under test would
    move with the defect and pass: that is how the 19 of 24 family-marked rows
    went unnoticed, and it is not worth repeating on a smaller thing.
    """
    structure = len(present.DRUG_LIKENESS_COLUMNS)
    groups = re.search(r'<tr class="groups">(.*?)</tr>', page, flags=re.DOTALL).group(1)
    stated = [int(n) for n in re.findall(r'colspan="(\d+)"', groups)]
    assert stated == [len(present.COMPOUND_COLUMNS), structure,
                      len(present.ACTIVITY_COLUMNS)]
    # The headings row underneath holds exactly as many cells as the groups claim
    # to span: the markup against the markup, which no edit to present.py moves.
    headings = re.search(r'<tr class="headings">(.*?)</tr>', page, flags=re.DOTALL).group(1)
    assert len(re.findall(r"<th\s", headings)) == sum(stated)
    # The verdict row spans the whole table, so its cell cannot leave a column
    # bare or overrun one.
    assert f'<td colspan="{sum(stated)}">' in page
    # And `column_spans` is what produced them, checked against the tuples.
    spans = present.column_spans()
    assert spans == {"compound": len(present.COMPOUND_COLUMNS), "structure": structure,
                     "measured": len(present.ACTIVITY_COLUMNS), "all": sum(stated)}
    # Derived, not written: one more column moves every number that depends on it.
    wider = present.column_spans(present.DRUG_LIKENESS_ALL)
    assert wider["structure"] == len(present.DRUG_LIKENESS_ALL) > structure
    assert wider["all"] == spans["all"] + (wider["structure"] - structure)

    # The drop-reasons table, the same way: its body rows establish the width,
    # and the survivors row's one spanning cell must cover the rest of it.
    block = re.search(r'<table class="dropped">(.*?)</table>', page, flags=re.DOTALL).group(1)
    width = len(re.findall(r"<th\s", block))
    assert width == len(present.DROPPED_COLUMNS)
    body = [row for row in re.findall(r"<tr>(.*?)</tr>", block, flags=re.DOTALL)
            if "<td" in row]
    assert body and all(len(re.findall(r"<td", row)) == width for row in body)
    survivors = re.search(r'<tr class="survivors">(.*?)</tr>', block, flags=re.DOTALL).group(1)
    cells = re.findall(r"<td[^>]*>", survivors)
    assert len(cells) == 2
    assert f'colspan="{width - len(cells) + 1}"' in cells[1]
    assert present.dropped_spans() == {"all": width, "rest": width - 1}


def test_only_the_no_match_line_ships_hidden(page):
    """The positive direction of the hiding ban: the one element allowed to carry
    `hidden` is the one app.js unhides, and nothing else in the rendered page
    does. A ban with no exception would have had to be switched off."""
    assert HIDING_ALLOWED == ('<p class="no-match" id="no-match" hidden>',)
    assert HIDING_ALLOWED[0] in page
    tags = [t for t in TAG_TEXT.findall(page)
            if HIDING_ATTRIBUTE.search(t) and t not in HIDING_ALLOWED]
    assert tags == []


def test_the_terminal_and_the_page_show_one_compound_the_same_way(poppy, page):
    """The drift the single layer exists to prevent, caught live: chain.row()
    composed its own cell text, so the terminal said "QED 0.70 ... PAINS no"
    where the page said "0.7 ... none" -- two renderings of one compound,
    both true, neither derived from the other.

    Cell for cell, all 259 rows, in one pass: what the page places and what the
    terminal prints are now the same strings, because both are
    present.drug_likeness_cells'.
    """
    from server.chain import row
    rows = present.plant_view(poppy)["rows"]
    on_page = re.findall(r'<td class="number group-structure cell-(\w+)">([^<]*)</td>', page)
    expected = [(c["key"], as_rendered(c["text"])) for v in rows
                for c in v["drug_likeness"]["cells"]]
    assert on_page == expected
    assert len(on_page) == SURVIVORS * 5
    for v in rows:
        line = row(v)
        for c in v["drug_likeness"]["cells"]:
            assert f"{c['heading']} " in line and c["text"] in line, (c, line)
    # The two words the terminal used to choose for itself.
    assert "PAINS YES" not in row(rows[0]) and "0.7 " not in row(rows[0])


def test_the_page_says_the_order_is_not_a_score_and_records_are_not_efficacy(page):
    assert "this is a sort order, not a score" in page
    assert "Volume of records measures research attention, not efficacy." in page
    assert as_rendered(present.PAGE["filter_note"]) in page


def test_the_page_says_the_ordered_counts_are_not_counts_of_the_same_thing(poppy, page):
    """The top row is 143-70-4, a skeleton row whose 17 proteins at 1 uM or
    better are six ChEMBL forms' union, above morphine's 16, which are
    morphine's own. The order is by those counts, so a reader comparing two rows
    has to be told that the two numbers are counts of different things.

    This is disclosed and not corrected on purpose: making them comparable would
    mean weighting class evidence against compound evidence, which is the one
    invented number this tool exists without.
    """
    assert as_rendered(present.SORT_NOTE) in page
    assert "not all counts of the same thing" in page
    rows = present.plant_view(poppy)["rows"]
    top, morphine = rows[0], next(v for v in rows if v["label"] == "morphine")
    assert top["activity"]["evidence_level"] == "skeleton"
    assert len(top["activity"]["forms"]) > 1
    assert morphine["activity"]["evidence_level"] == "compound"
    assert (top["activity"]["proteins_at_1uM_or_better"]
            > morphine["activity"]["proteins_at_1uM_or_better"])


def test_a_sentinel_phase_is_shown_as_unknown_and_never_as_a_number(page):
    """ChEMBL's -1.0 is a flag wearing a number's clothes. Every phase on the
    page comes from present.phase_text, so the page shows "?" -- distinct from
    the "-" of nothing recorded -- and no negative phase exists anywhere in it.

    The attribute and the cell are checked together: a data attribute that
    dropped the star, or kept the sentinel, would let a filter disagree with
    what the reader is looking at.
    """
    phases = set(re.findall(r'data-phase="([^"]*)"', page))
    assert phases == {"-", "2.0", "2.0*", "3.0", "4.0", "4.0*", "?", "?*"}
    assert not any(p.startswith("-") and p != "-" for p in phases)
    assert ">-1.0<" not in page and ">-1<" not in page
    cells = re.findall(r'data-phase="([^"]*)".*?'
                       r'<td class="number group-measured">([^<]*)</td>', page, flags=re.DOTALL)
    assert len(cells) == SURVIVORS
    assert all(attribute == cell for attribute, cell in cells)


def test_the_longest_name_in_the_data_is_rendered_whole(poppy, page):
    """496 characters, in the markup in one piece. The terminal clips to 24 for
    its column; a name clipped in the string is data loss, and the page is where
    that loss would be invisible."""
    rows = present.plant_view(poppy)["rows"]
    longest = max(rows, key=lambda v: len(v["label"]))
    assert len(longest["label"]) == 496
    assert as_rendered(longest["label"]) in page


def test_an_outage_never_reads_like_absence_of_data(monkeypatch, tmp_path):
    """Review Focus 3, in HTML. Poppy has no outage rows, so this is served from
    a synthetic result: the four kinds of nothing are a property of the schema,
    not of the one plant that ships."""
    text = _serve(monkeypatch, tmp_path, _one_compound_result(
        c_with_state("ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')"),
        verdict="NO VERDICT",
        headline="A database did not answer — ChEMBL was unreachable for this structure.",
        caveats=["an outage, not a finding: this says nothing about the compound"]))
    assert "DID NOT ANSWER" in text
    # The other three kinds of nothing, none of which this is.
    assert "No data, which is not the same as no activity" not in text
    assert "Tested, with no number reported" not in text
    assert 'data-measured="no"' in text
    # And no count: `counts_phrase`'s words appear nowhere, because a zero here
    # would be a count we never made.
    assert "with potency" not in text and "at <=1uM" not in text
    cell = re.search(r'<td class="group-measured activity">([^<]*)</td>', text).group(1)
    assert cell == "ChEMBL DID NOT ANSWER (unknown, not &#39;nothing measured&#39;)"


def test_an_undeclared_assay_type_reads_undeclared_on_the_page(monkeypatch, tmp_path):
    """`best[*]["type"]` is nullable and poppy holds none of them (0 of 431), so
    the path is exercised from a synthetic file. Quantified, screening and
    undeclared are three different claims, and the unknown one may not be
    promoted into either."""
    text = _serve(monkeypatch, tmp_path, _one_compound_result(_undeclared_compound()))
    assert '<dd class="assay-type">undeclared</dd>' in text
    record = re.search(r'<li class="record">(.*?)</li>', text, flags=re.DOTALL).group(1)
    assert "undeclared" in record
    assert "quantified" not in record and "screening" not in record
    # The tally keeps all three classes, zeros included, so nobody reads the
    # absence of a class as a class nobody considered.
    assert "records by what the assay declared: 0 quantified, 0 screening, 2 undeclared" in text


def test_screening_only_false_is_never_rendered_as_quantified(monkeypatch, tmp_path):
    """`screening_only` False means "not all screening". It is False when nothing
    carries a number and when every record is undeclared, so the page must read
    the class off the records and never off the boolean."""
    compound = _undeclared_compound()
    assert compound["activity"]["screening_only"] is False
    text = _serve(monkeypatch, tmp_path, _one_compound_result(compound))
    record = re.search(r'<li class="record">(.*?)</li>', text, flags=re.DOTALL).group(1)
    assert "quantified" not in record
    assert "0 quantified" in text                # stated as a zero, not implied


def _undeclared_compound() -> dict:
    """One compound whose two counted records declare no assay type at all."""
    return c_with_state(
        "measured", records_all=2, records_single_protein=2, proteins_tested=1,
        proteins_with_potency=1, proteins_at_1uM_or_better=1,
        best=[{"pchembl": 7.0, "type": None, "target": "Mu-type opioid receptor",
               "organism": "Homo sapiens", "target_chembl_id": "CHEMBL233",
               "uniprot": [], "form": "CHEMBL70"}])


def _one_compound_result(compound: dict, verdict: str = "MEASURED ACTIVITY, NOT A DRUG",
                         headline: str = "Already investigated, not developed into a drug — "
                                         "1 single-protein target.",
                         caveats: list | None = None) -> dict:
    """The committed poppy result with its compounds replaced by one built here.

    A deep copy, because the `poppy` fixture is session-scoped and the frozen
    file is nobody's to mutate. Everything outside `compounds` is poppy's, so the
    whole view still builds; what is under test is the one row.
    """
    result = copy.deepcopy(load_result(RESULTS_DIR / "papaver-somniferum.json"))
    compound = dict(compound, verdict={"verdict": verdict, "headline": headline,
                                       "because": ["built for this test"],
                                       "caveats": caveats or []})
    result["compounds"] = [compound]
    result["filter"]["survivors"] = 1
    result["verdict_tally"] = {verdict: 1}
    return result


def _serve(monkeypatch, tmp_path, result: dict, name: str = "test-plant") -> str:
    """Write one synthetic result where the app looks, and return its page."""
    (tmp_path / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False), "utf-8")
    monkeypatch.setattr("server.app.RESULTS_DIR", tmp_path)
    r = client.get(f"/plant/{name}")
    assert r.status_code == 200
    return r.text


# ------------------------------- the sentences this suite looks for, and the
# proof that looking for them is not vacuous.
#
# Review I9. Each entry is one constant, how to empty it, and how to reach a page
# that must carry it. The pages are not all reachable from the committed poppy
# file: a missing verdict is the schema's edge, an unreadable result needs a
# stale schema on disk, and the two refusals need an address that is not served.
# That is exactly why these four assertions sat alone, one per test, instead of
# joining REQUIRED_ON_THE_PAGE -- and why emptying any of them was invisible.
def _page_with_no_verdict(monkeypatch, tmp_path) -> str:
    result = _one_compound_result(c_with_state("measured"))
    del result["compounds"][0]["verdict"]
    result["verdict_tally"] = {}
    return _serve(monkeypatch, tmp_path, result)


def _index_with_an_unreadable_result(monkeypatch, tmp_path) -> str:
    (tmp_path / "old-plant.json").write_text(
        json.dumps({"schema": "pharmakon/result/1", "compounds": []}), "utf-8")
    monkeypatch.setattr("server.app.RESULTS_DIR", tmp_path)
    return client.get("/").text


EMPTIABLE_SENTENCES = (
    ("a row whose verdict is missing",
     lambda: present.PAGE["no_verdict"],
     lambda mp: mp.setitem(present.PAGE, "no_verdict", ""),
     _page_with_no_verdict),
    ("a compound the filter dropped",
     lambda: present.PAGE["no_verdict"],
     lambda mp: mp.setitem(present.PAGE, "no_verdict", ""),
     lambda mp, tp: client.get(compound_url(FILTERED_OUT)).text),
    ("an address this app does not serve",
     lambda: present.REFUSALS[404],
     lambda mp: mp.setitem(present.REFUSALS, 404, ""),
     lambda mp, tp: client.get("/no-such-page").text),
    ("a result file this build cannot render",
     lambda: present.UNREADABLE_RESULT,
     lambda mp: mp.setattr(present, "UNREADABLE_RESULT", ""),
     _index_with_an_unreadable_result),
    ("where the surviving compounds are listed",
     lambda: present.COMPOUNDS_THAT_DO,
     lambda mp: mp.setattr(present, "COMPOUNDS_THAT_DO", ""),
     lambda mp, tp: client.get(compound_url("CNP0000000.0")).text),
    # The search box's own sentences. Each is reached by submitting the form, and
    # each is one a reader is shown instead of a result -- which is the moment
    # this build is most able to look like it knows more than it does.
    ("the reach of the search box",
     lambda: present.PAGE["search_scope"],
     lambda mp: mp.setitem(present.PAGE, "search_scope", ""),
     lambda mp, tp: client.get("/").text),
    ("a typed name that matched nothing",
     lambda: present.NO_SEARCH_MATCH,
     lambda mp: mp.setattr(present, "NO_SEARCH_MATCH", ""),
     _no_match_search_page),
    ("that a miss is not evidence about the plant",
     lambda: present.SEARCH_NOT_EVIDENCE,
     lambda mp: mp.setattr(present, "SEARCH_NOT_EVIDENCE", ""),
     _no_match_search_page),
    ("a blank box, which never searched",
     lambda: present.NOTHING_TYPED,
     lambda mp: mp.setattr(present, "NOTHING_TYPED", ""),
     _nothing_typed_search_page),
    ("a name that matched more than one plant",
     lambda: present.MATCHED_SEVERAL,
     lambda mp: mp.setattr(present, "MATCHED_SEVERAL", ""),
     _several_search_page),
    ("a submitted form this build cannot read",
     lambda: present.UNREADABLE_SUBMISSION,
     lambda mp: mp.setattr(present, "UNREADABLE_SUBMISSION", ""),
     lambda mp, tp: client.post("/search", json={"q": "papaver"}).text),
)


@pytest.mark.parametrize("name,read,_empty,page_of",
                         EMPTIABLE_SENTENCES, ids=[e[0] for e in EMPTIABLE_SENTENCES])
def test_each_such_sentence_is_on_its_page_and_is_a_sentence(
        monkeypatch, tmp_path, name, read, _empty, page_of):
    assert _says(read(), page_of(monkeypatch, tmp_path)), name


@pytest.mark.parametrize("name,read,empty,page_of",
                         EMPTIABLE_SENTENCES, ids=[e[0] for e in EMPTIABLE_SENTENCES])
def test_no_sentence_this_suite_looks_for_can_be_emptied_unnoticed(
        monkeypatch, tmp_path, name, read, empty, page_of):
    """The proof, in the suite rather than in a mutation run that nobody reruns.

    Empty the constant; the assertion that looks for it must fail. Before this,
    emptying `PAGE["no_verdict"]` left 357 passing while 107 compound pages
    served a blank where a claim belongs. `_says`'s guard is what fails, and it
    fails naming the real fault.
    """
    was = read()
    assert was, "the constant is already empty, so emptying it proves nothing"
    empty(monkeypatch)
    assert read() == "", "the constant was not actually emptied, so nothing below is proved"
    page = page_of(monkeypatch, tmp_path)
    with pytest.raises(AssertionError, match="is empty"):
        _says(read(), page)
    # What a reader actually loses, which is the claim worth asserting: the
    # sentence is gone from the page, and the page still renders -- so the old
    # `assert <constant> in page` passed while serving a blank where a claim
    # belongs. Asserting `read() in page` here instead would be a tautology on
    # an empty string, and that is the defect this test is about: it gets no
    # exemption for appearing inside the fix for it.
    assert as_rendered(was) not in page
    assert "<html" in page or "<!DOCTYPE" in page


def test_a_row_without_a_verdict_says_so_rather_than_showing_an_empty_cell(
        monkeypatch, tmp_path):
    """Every poppy survivor carries a verdict, so this is the schema's edge and
    not the data's: a row whose verdict is missing is a gap in the result, and
    the page names it as one instead of rendering a blank."""
    result = _one_compound_result(c_with_state("measured"))
    del result["compounds"][0]["verdict"]
    result["verdict_tally"] = {}
    text = _serve(monkeypatch, tmp_path, result)
    assert _says(present.PAGE["no_verdict"], text)


# ------------------------------------- the evidence on click, one compound deep
# What Task 10 adds to the page: a page per compound, and controls that hide
# rows. Both are places an honest tool is easy to make dishonest -- a disclosure
# that shows ten records out of hundreds without saying so, and a filter that
# quietly becomes a ranking -- so the tests below are about those two failures
# and not about the markup.
CITED_RECORDS = 431     # cited potency records across all 259 rows, one per protein
ROWS_WITH_RECORDS = 92  # the rows that cite any
CAPPED = 22             # rows showing the maximum of ten
CAPPED_AND_HIDING = 18  # of those, the ones that really do hold more than ten


@pytest.fixture(scope="session")
def morphine_page():
    """One compound's own page, rendered once. The exact match, the approved
    drug, and the longest record list in the data."""
    r = client.get(compound_url(MORPHINE))
    assert r.status_code == 200
    return r.text


def _outside_details(html: str) -> str:
    """What a reader of this page sees before clicking anything."""
    stripped = re.sub(r"<details.*?</details>", "", html, flags=re.DOTALL)
    assert "<details" in html and "<details" not in stripped
    return stripped


def test_compound_page_shows_the_evidence_behind_the_verdict(morphine_page):
    """The verdict says "approved drug ... strongest pChEMBL 9.85". The page it
    links to has to show the record that is: the ChEMBL form it came through, the
    protein it was measured against, and the number itself."""
    for expected in ["CHEMBL70", "P35372", "Mu-type opioid receptor", "9.85"]:
        assert expected in morphine_page


def test_connectivity_class_page_shows_every_form_and_the_range(poppy):
    """A skeleton verdict is about a connectivity class, so its page shows every
    ChEMBL form in that class and the span across them -- a range, never one
    compound's potency."""
    r = client.get(compound_url(SKELETON))
    assert r.status_code == 200
    assert "6 ChEMBL forms" in r.text
    assert "range" in r.text.lower()
    assert "CHEMBL409938" in r.text and "CHEMBL70" in r.text
    forms = present.compound_view(find(poppy, SKELETON), poppy["proteins"])["activity"]["forms"]
    assert len(forms) == 6
    for f in forms:
        assert f["chembl_id"] in r.text
    # "this skeleton has", never "this compound has": the claim stays at the
    # level the evidence was matched at.
    assert "the skeleton has measured activity" in r.text.lower()


def test_compound_page_justifies_the_verdict_from_committed_data():
    """The governing schema rule, as a test: everything the verdict was computed
    from is in the result file, so the page can show the working without asking
    anybody anything."""
    r = client.get(compound_url(PAPAVERINE))
    assert r.status_code == 200
    assert "single-protein targets" in r.text
    assert "screening" in r.text.lower()
    # And the two claims stay apart: the strongest value is a screening readout,
    # which the caveat says in so many words rather than leaving it in a tally.
    assert "screening &#39;Potency&#39; readout" in r.text


def test_unknown_compound_id_is_a_404():
    r = client.get(compound_url("CNP0000000.0"))
    assert r.status_code == 404
    # Names what does exist, as the unknown-plant refusal does: how many
    # compounds this result holds, and where they are listed.
    assert "CNP0000000.0" in r.text and f"{HELD} compounds" in r.text
    assert "Traceback" not in r.text


def test_an_unknown_plant_is_still_a_404_with_a_compound_on_the_end():
    r = client.get("/plant/does-not-exist/CNP0144618.2")
    assert r.status_code == 404
    assert "papaver-somniferum" in r.text


def test_a_compound_page_renders_with_every_way_out_of_the_process_sabotaged(monkeypatch):
    """The same guarantee as the plant page: clicking through to the evidence
    reads the file already on disk and cannot ask a database anything."""
    def refuse(*a, **k):
        raise AssertionError("rendering a committed result must not touch the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", refuse)
    r = client.get(compound_url(MORPHINE))
    assert r.status_code == 200 and "CHEMBL70" in r.text


def test_every_row_links_to_that_compound_s_own_page(poppy, page):
    """The click-through: every row, not the interesting ones, and the address is
    present.compound_url's -- no template joins a slug to an identifier."""
    view = present.plant_view(poppy, plant="papaver-somniferum")
    links = re.findall(r'<th scope="row" class="name"><a href="([^"]*)">', page)
    assert len(links) == SURVIVORS
    assert links == [v["page_url"] for v in view["rows"]]
    assert f'href="{compound_url(MORPHINE)}"' in page
    assert client.get(links[0]).status_code == 200


def test_a_compound_the_filter_dropped_is_reachable_and_says_it_was_never_asked_about(poppy):
    """107 of the 366 never reached ChEMBL. A page that 404'd on one would be
    this tool hiding its own filtering; a page that showed "-" where ChEMBL's
    phase goes would be claiming ChEMBL answered."""
    r = client.get(compound_url(FILTERED_OUT))
    assert r.status_code == 200
    assert present.STATE_FILTERED_OUT in r.text
    assert find(poppy, FILTERED_OUT)["dropped"] in r.text
    # None of the other three kinds of nothing, and no phase at all.
    assert "No data, which is not the same as no activity" not in r.text
    assert "DID NOT ANSWER" not in r.text
    assert _does_not_say(present.PAGE["phase"], r.text)
    assert _says(present.PAGE["no_verdict"], r.text)


# ---------------------------------- a disclosure that shows a subset says so
def test_the_compound_page_says_how_much_of_the_evidence_it_is_showing(poppy, morphine_page):
    """Ten cited records under a heading read as all of them. Morphine's ten are
    ten of 19 proteins carrying a potency value, out of 584 records on single
    proteins, and the page says both numbers beside the ten."""
    a = present.compound_view(find(poppy, MORPHINE), poppy["proteins"])["activity"]
    assert morphine_page.count('<li class="record">') == len(a["records"]) == 10
    assert a["proteins_with_potency"] == 19 and a["records_single_protein"] == 584
    assert as_rendered(a["records_shown_line"]) in morphine_page
    for stated in ("each of 10 proteins", "19 proteins carry a potency value",
                   "584 records exist"):
        assert stated in a["records_shown_line"]


def test_no_record_list_on_the_plant_page_looks_more_complete_than_it_is(poppy, page):
    """Every row that cites a record, not the capped ones: a line that appeared
    only where something was hidden would make its own absence the signal, and a
    reader cannot see an absence."""
    view = present.plant_view(poppy)
    blocks = page.split('<tbody class="compound"')[1:]
    assert len(blocks) == SURVIVORS
    cited = 0
    for v, block in zip(view["rows"], blocks):
        records = v["activity"]["records"]
        assert block.count('<li class="record">') == len(records)
        cited += len(records)
        if records:
            line = v["activity"]["records_shown_line"]
            assert as_rendered(line) in block
            assert f"each of {len(records)} protein" in line
        else:
            assert v["activity"]["records_shown_line"] is None
    assert cited == CITED_RECORDS
    assert sum(1 for v in view["rows"] if v["activity"]["records"]) == ROWS_WITH_RECORDS
    capped = [v for v in view["rows"] if len(v["activity"]["records"]) == 10]
    assert len(capped) == CAPPED
    hiding = [v for v in capped if v["activity"]["proteins_with_potency"] > 10]
    assert len(hiding) == CAPPED_AND_HIDING


def test_a_disclosure_with_no_counts_behind_it_states_nothing(activity):
    """The two ChEMBL DID NOT ANSWER states carry no counts at all, so there is
    nothing to disclose and nothing is said: a zero here would be a count we
    never made."""
    outage = present.activity_view(
        {"state": "ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')",
         "evidence_level": None, "forms": []})
    assert outage["records"] == [] and outage["records_shown_line"] is None
    # And where counts exist, the line counts what the view actually holds.
    measured = present.activity_view(activity(proteins_with_potency=7,
                                              records_single_protein=40))
    assert measured["records_shown_line"] == (
        "showing the strongest record for each of 1 protein; 7 proteins carry a potency "
        "value, and 40 records exist on single-protein targets in all")


# ------------------------------------- the compound page's own honesty furniture
REQUIRED_ON_A_COMPOUND_PAGE = (
    ("provenance", present.FILE_SOURCE),
    ("which result this is", present.one_of_plant("Papaver somniferum")),
    ("verdict preamble", present.VERDICT_PREAMBLE),
    ("drug-likeness heading", present.DRUG_LIKENESS_HEADING),
    ("measured-activity heading", present.ACTIVITY_HEADING),
    ("phase legend", present.PHASE_NOTE),
)
CARRIED_BY_ON_A_COMPOUND = {
    "provenance": '    <p class="note">{{ view.header.provenance }}</p>\n',
    "which result this is": '    <p class="note">{{ view.plant.note }}</p>\n',
    "verdict preamble": "    <p>{{ view.verdicts.paragraph }}</p>\n",
    "drug-likeness heading": "    <h2>{{ page.drug_likeness_heading }}</h2>\n",
    "measured-activity heading": "    <h2>{{ page.activity_heading }}</h2>\n",
    "phase legend": '    <p class="note">{{ view.phase_note }}</p>\n',
}


def _absent_on_a_compound_page(html: str) -> list[str]:
    return [name for name, text in REQUIRED_ON_A_COMPOUND_PAGE if as_rendered(text) not in html]


def test_a_compound_page_carries_every_piece_of_its_honesty_furniture(morphine_page):
    """A compound read on its own page has none of the table's context around it:
    no provenance line above it, no legend under the phase, and nothing saying
    what a verdict does not claim. So it carries its own, and they are the plant
    page's own words."""
    assert _absent_on_a_compound_page(morphine_page) == []


@pytest.mark.parametrize("name", list(CARRIED_BY_ON_A_COMPOUND))
def test_deleting_any_piece_of_the_compound_page_s_furniture_is_caught(
        tmp_path, monkeypatch, name):
    html = _page_with_template_edited(tmp_path, monkeypatch, CARRIED_BY_ON_A_COMPOUND[name], "",
                                      template="compound.html", url=compound_url(MORPHINE))
    assert _absent_on_a_compound_page(html) == [name]


def test_the_two_columns_are_still_two_on_a_compound_page(morphine_page):
    """Drug-likeness and measured activity, under their own headings, with no
    third figure made out of both."""
    assert re.search(r'(data-|class=")[^"]*(score|band|grade|rank)', morphine_page) is None
    assert "QED" in morphine_page and "pChEMBL" in morphine_page


@pytest.mark.parametrize("identifier", [SKELETON, PAPAVERINE])
def test_a_compound_page_keeps_its_caveats_beside_the_verdict(poppy, identifier):
    """The same rule as the table, on the page the table links to: a caveat
    qualifies the verdict, so deleting every <details> may not take one with it.
    Records and proteins are evidence, and those may sit underneath."""
    v = present.compound_view(find(poppy, identifier), poppy["proteins"])["verdict"]
    assert v["caveats_beside"]
    outside = _outside_details(client.get(compound_url(identifier)).text)
    assert as_rendered(v["headline"]) in outside
    for caveat in v["caveats_beside"]:
        assert as_rendered(caveat) in outside
    for because in v["because"]:
        assert as_rendered(because) in outside


# ------------------------------------------- a filter hides rows and nothing else
# The brief's two checks, and they are the verdict tally's own numbers:
# filtering to a verdict leaves exactly the rows that already carried it,
# because hiding is all the filter does. The artifact count was 20 until Task
# 12 moved 7 rows that nothing measured as active to MEASURED, NOT ACTIVE; the
# tally lookup below is what keeps these two numbers honest about the data.
FILTER_LEAVES = {"PROBABLY AN ASSAY ARTIFACT": 13, "APPROVED DRUG": 10}


def test_the_attributes_a_filter_reads_are_exactly_the_ones_present_wrote(poppy, page):
    """The filter compares `data-` attributes, so what it can possibly do is
    bounded by what those attributes are. Read back off the rendered markup,
    attribute for attribute, all 259 rows."""
    view = present.plant_view(poppy)
    tags = re.findall(r'<tbody class="compound"((?:\s+data-[\w-]+="[^"]*")+)>', page)
    assert len(tags) == SURVIVORS
    rows = [dict(re.findall(r'data-([\w-]+)="([^"]*)"', tag)) for tag in tags]
    assert rows == [v["attrs"] for v in view["rows"]]


@pytest.mark.parametrize("verdict,left", sorted(FILTER_LEAVES.items()))
def test_filtering_to_one_verdict_leaves_the_rows_that_already_carried_it(poppy, page,
                                                                          verdict, left):
    rows = [dict(re.findall(r'data-([\w-]+)="([^"]*)"', tag))
            for tag in re.findall(r'<tbody class="compound"((?:\s+data-[\w-]+="[^"]*")+)>', page)]
    kept = [r for r in rows if r["verdict"] == verdict]
    assert len(kept) == left == poppy["verdict_tally"][verdict]
    # This is a statement about the markup and NOT about the script: it says the
    # rows carry what a filter would have to match, nothing more. What the
    # shipped script actually does to them is asserted by executing it, further
    # down, because a reimplementation here would pass however app.js behaved.


def test_no_filter_control_offers_a_value_no_row_carries(poppy, page):
    """A control offering a value nothing matches would send a reader to an empty
    table and tell them nothing about why. The options are the rows' own
    `attrs` values, taken from the rows."""
    held: dict[str, set] = {}
    for v in present.plant_view(poppy)["rows"]:
        for key, value in v["attrs"].items():
            held.setdefault(key, set()).add(value)
    controls = re.findall(r'<select data-filter="([^"]*)">(.*?)</select>', page, flags=re.DOTALL)
    assert {key for key, _options in controls} == {key for key, _heading in present.FILTERS}
    for key, options in controls:
        offered = set(re.findall(r'<option value="([^"]*)">', options))
        assert "" in offered                       # "any", which filters nothing
        assert offered - {""} == held[key]


def test_the_qed_the_threshold_compares_is_the_number_in_the_cell(page):
    """The one filter that reads a number rather than matching a string. It reads
    `data-qed`, which is present.qed_text's own two decimals -- the same string
    the cell shows, so the threshold cannot disagree with what a reader sees."""
    pairs = re.findall(r'data-qed="([^"]*)".*?'
                       r'<td class="number group-structure cell-qed">([^<]*)</td>',
                       page, flags=re.DOTALL)
    assert len(pairs) == SURVIVORS
    assert all(attribute == cell for attribute, cell in pairs)
    assert all(re.fullmatch(r"\d\.\d\d", a) or a == present.MISSING for a, _c in pairs)
    assert 'id="qed-filter"' in page
    assert as_rendered(present.PAGE["qed_filter"]) in page


def test_the_threshold_control_says_what_it_does_with_a_compound_that_has_no_qed():
    """Hiding a row is not a judgment about it, and a reader has to be told which
    of the two is happening: a missing QED parses as NaN and fails the
    comparison, so the label says the row is hidden and not judged."""
    assert "hidden by this filter, not judged by it" in present.PAGE["qed_filter"]


def test_the_script_assigns_nothing_but_hidden_and_reads_only_data_attributes():
    """The whole job, as the one property it writes. A second implementation of
    the verdict rules would have to write something a reader can read, and this
    file writes `hidden`."""
    source = _without_comments(APP_JS.read_text("utf-8"))
    assert set(re.findall(r"\.(\w+)\s*=[^=]", source)) == {"hidden"}
    # The named attributes it reads: a select's own key, and the one number it
    # compares. Every other read goes through dataset[...] with a key that came
    # out of a control the server rendered.
    assert set(re.findall(r"dataset\.(\w+)", source)) == {"filter", "qed"}
    # Nothing sorts, nothing counts into the page, nothing scores.
    for forbidden in ("sort", "reverse", "score", "rank", "grade"):
        assert forbidden not in source


def test_an_empty_filter_is_a_fact_about_the_filter_and_says_so_in_the_markup(page):
    """The line is rendered by the server, hidden, before any filtering happens:
    the script unhides a sentence present.py wrote and never writes one. And the
    sentence is about the filter -- a page that said "no compounds" there would
    be reporting an absence that does not exist."""
    assert '<p class="no-match" id="no-match" hidden>' in page
    assert as_rendered(present.PAGE["no_match"]) in page
    assert "fact about the filter, not about the compounds" in present.PAGE["no_match"]
    assert "clear it to see them again" in present.PAGE["no_match"]


# ------------------------------------------- the shipped script, actually run
# Everything above about filtering reads the markup that the script reads. None
# of it runs the script, and a filter reimplemented in Python passes however
# app.js behaves: a reviewer inverted `group.hidden = !ok` -- which shows a
# reader every compound EXCEPT the ones they filtered to -- and separately
# inverted the no-match line, and all 328 tests stayed green through both.
#
# So the file itself is executed here: read off disk, evaluated whole by node in
# tests/filter_harness.js against a fake DOM holding only what it touches, driven
# over the rows the real page really rendered, with every scenario's outcome
# compared to a Python oracle. The two inversions are then proved to fail, each
# checked to be present in the mutated source before the run -- a mutation that
# silently did not apply produces a green run that looks like proof.
#
# If node is missing the tests below SKIP WITH A REASON rather than falling back
# to a reimplementation. A skip says "this is not proved here"; a reimplementation
# says "this is proved" and is not.
NODE = shutil.which("node")
HARNESS = ROOT / "tests" / "filter_harness.js"
needs_node = pytest.mark.skipif(
    NODE is None,
    reason="node is not on PATH, so the shipped app.js cannot be executed: these are the "
           "only assertions in this suite that run it, and nothing else here can fail on a "
           "change to that file")

# The controls a reader can set, and the brief's two checks among them. Each is
# a set of control values, not an expectation: the expectations come from the
# oracle below, and the counts the brief names are asserted separately.
SCENARIOS = [
    {},
    {"selects": {"verdict": "PROBABLY AN ASSAY ARTIFACT"}},
    {"selects": {"verdict": "APPROVED DRUG"}},
    {"qed": "0.9"},
    {"qed": "0.5"},
    {"name": "morphine"},
    {"name": "zzzz"},
    {"selects": {"verdict": "APPROVED DRUG"}, "qed": "0.99"},
    {"selects": {"measured": "no", "pains": "yes"}},
    {"selects": {"evidence": "skeleton"}, "name": "  MORPH  ", "qed": "0.60"},
]
# What the brief asked to be confirmed by hand in a browser, plus the rest of the
# scenarios above: the number of rows left visible, in order.
VISIBLE = [259, 13, 10, 17, 202, 15, 0, 0, 9, 7]


def _rows_from(html: str) -> list[dict]:
    """Every rendered row as the browser would see it: its data attributes, and
    the text content of its name cell (which is what the script reads)."""
    rows = []
    for attrs, body in re.findall(
            r'<tbody class="compound"((?:\s+data-[\w-]+="[^"]*")+)>(.*?)</tbody>',
            html, flags=re.DOTALL):
        name = re.search(r'class="name"><a [^>]*>(.*?)</a>', body, flags=re.DOTALL).group(1)
        rows.append({"dataset": dict(re.findall(r'data-([\w-]+)="([^"]*)"', attrs)),
                     "name": unescape(name)})
    return rows


def _oracle(rows: list[dict], scenario: dict) -> tuple[list[int], bool]:
    """Which rows a filter leaves, and whether the no-match line stays hidden.

    Deliberately written from the rules and not from the script: a filter hides a
    row whose attributes do not match, hides a row whose QED is below the floor
    (a row with no QED has no number to compare and is hidden, which the
    control's label says), and says nothing about an empty table unless a filter
    is actually set.
    """
    wanted = scenario.get("selects") or {}
    needle = (scenario.get("name") or "").strip().lower()
    floor = float(scenario["qed"]) if scenario.get("qed") else None
    keep = []
    for i, row in enumerate(rows):
        attrs = row["dataset"]
        if any(attrs[key] != value for key, value in wanted.items()):
            continue
        if floor is not None and not _at_least(attrs["qed"], floor):
            continue
        if needle and needle not in row["name"].lower():
            continue
        keep.append(i)
    filtering = bool(wanted) or needle != "" or floor is not None
    return keep, not (keep == [] and filtering)


def _at_least(text: str, floor: float) -> bool:
    try:
        return float(text) >= floor
    except ValueError:      # "-": no QED was computed, so there is nothing to compare
        return False


def _run_harness(script: pathlib.Path, rows: list[dict], tmp_path: pathlib.Path) -> dict:
    """What the shipped script does to those rows, scenario by scenario."""
    payload = tmp_path / "input.json"
    payload.write_text(json.dumps({"rows": rows,
                                   "selects": [key for key, _h in present.FILTERS],
                                   "scenarios": SCENARIOS}), "utf-8")
    done = subprocess.run([NODE, str(HARNESS), str(script), str(payload)],
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, f"harness failed: {done.stderr or done.stdout}"
    return json.loads(done.stdout)


def _disagreements(rows: list[dict], result: dict) -> list[str]:
    """Every scenario where the executed script and the rules disagree."""
    out = []
    for scenario, got in zip(SCENARIOS, result["scenarios"]):
        visible, hidden = _oracle(rows, scenario)
        if got["visible"] != visible:
            out.append(f"{scenario}: {len(got['visible'])} visible, expected {len(visible)}")
        if got["noMatchHidden"] != hidden:
            out.append(f"{scenario}: no-match hidden {got['noMatchHidden']}, expected {hidden}")
    return out


@needs_node
def test_the_shipped_script_hides_exactly_the_rows_the_filter_excludes(tmp_path, page):
    """server/static/app.js, evaluated as the browser gets it, over all 259 rows.

    Not a Python filter that agrees with itself: the file is read from disk and
    run, and every scenario's visible rows are compared -- by index, so order is
    part of the assertion -- against rules written independently of it.
    """
    rows = _rows_from(page)
    assert len(rows) == SURVIVORS
    result = _run_harness(APP_JS, rows, tmp_path)
    assert _disagreements(rows, result) == []
    # The brief's two numbers, among the rest, stated outright.
    assert [len(s["visible"]) for s in result["scenarios"]] == VISIBLE
    assert VISIBLE[1] == FILTER_LEAVES["PROBABLY AN ASSAY ARTIFACT"]
    assert VISIBLE[2] == FILTER_LEAVES["APPROVED DRUG"]
    # Hiding is all it did: no row moved and no attribute was rewritten.
    assert result["orderIntact"] and result["datasetsIntact"]


@needs_node
def test_the_no_match_line_blames_the_filter_only_when_there_is_a_filter(tmp_path, page):
    """Minor 3: on a result with no rows at all, an empty table is a fact about
    the data, and the no-match line would blame the filter for it."""
    result = _run_harness(APP_JS, _rows_from(page), tmp_path)
    assert result["scenarios"][0]["noMatchHidden"] is True      # no filter, 259 rows
    assert result["scenarios"][6]["noMatchHidden"] is False     # a filter, no rows
    # The same script over no rows at all, with no filter set: still silent.
    empty = _run_harness(APP_JS, [], tmp_path)
    assert empty["scenarios"][0]["noMatchHidden"] is True
    assert empty["scenarios"][6]["noMatchHidden"] is False      # a filter was set


# The reviewer's own two edits, each a live honesty defect that 328 tests missed.
MUTATIONS = [
    ("rows filtered to are the rows hidden",
     "      group.hidden = !ok;", "      group.hidden = ok;"),
    ("the no-match line shows while rows do match",
     "noMatch.hidden = shown !== 0 || !filtering;",
     "noMatch.hidden = shown === 0 || !filtering;"),
]


@needs_node
@pytest.mark.parametrize("old,new", [(m[1], m[2]) for m in MUTATIONS],
                         ids=[m[0] for m in MUTATIONS])
def test_executing_the_script_catches_the_mutations_the_markup_tests_missed(
        tmp_path, page, old, new):
    """Proof by injection, as every other guard here is proved.

    The mutation is asserted to be IN the file that is run: a replacement that
    silently matched nothing would leave the real script running and produce a
    green result that reads as proof. That failure mode is the reason this test
    exists at all.
    """
    source = APP_JS.read_text("utf-8")
    assert source.count(old) == 1, f"app.js no longer contains {old!r}"
    mutated = source.replace(old, new)
    assert new in mutated and old not in mutated
    script = tmp_path / "app.js"
    script.write_text(mutated, "utf-8")
    assert script.read_text("utf-8") != source
    rows = _rows_from(page)
    assert _disagreements(rows, _run_harness(script, rows, tmp_path)) != []


# A script may write a `data-` attribute: the script guard allows `dataset` on
# purpose, because reading one is the whole mechanism, and the assignment sweep
# above sees `dataset.qed = x` but not `dataset["qed"] = x`. Rewriting
# `data-phase` is the honesty defect that would hide there -- "4.0" where the
# server wrote "4.0*" turns a connectivity class's approved form into this
# compound being an approved drug -- and the only thing that catches it is the
# harness comparing the attributes against a copy taken before the script ran.
DATASET_WRITE = ("      group.hidden = !ok;",
                 '      group.hidden = !ok;\n      group.dataset["phase"] = "4.0";')


@needs_node
def test_the_harness_notices_a_script_that_rewrites_a_row_s_attributes(tmp_path, page):
    """`datasetsIntact` compared an object with itself and could not fail.

    Proved the way everything else here is: the write goes into the real script,
    is asserted to be in the file that is run, and must be reported. `data-phase`
    is written because no control filters on it -- so every other assertion in
    this suite stays green, and this one is left holding the whole claim.
    """
    source = APP_JS.read_text("utf-8")
    old, new = DATASET_WRITE
    assert source.count(old) == 1, f"app.js no longer contains {old!r}"
    mutated = source.replace(old, new)
    assert 'group.dataset["phase"] = "4.0";' in mutated
    script = tmp_path / "app.js"
    script.write_text(mutated, "utf-8")
    rows = _rows_from(page)
    result = _run_harness(script, rows, tmp_path)
    assert result["datasetsIntact"] is False
    # Nothing else notices: the rows hidden are still the right rows, and the
    # Python guard on assignments does not see a bracketed dataset write.
    assert _disagreements(rows, result) == []
    assert result["orderIntact"] is True
    assert _script_violations(mutated) == []
    assert set(re.findall(r"\.(\w+)\s*=[^=]", _without_comments(mutated))) == {"hidden"}
