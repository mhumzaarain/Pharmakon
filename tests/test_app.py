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
import urllib.request

import pytest
from conftest import c_with_state
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient
from jinja2 import StrictUndefined
from markupsafe import escape

from server import present
from server.app import RESULTS_DIR, _result_path, app, templates
from server.chain import SCHEMA, SchemaMismatch, load_result

client = TestClient(app)

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "server" / "templates"
TEMPLATES = sorted(TEMPLATE_DIR.glob("*.html"))
APP_PY = ROOT / "server" / "app.py"
APP_JS = ROOT / "server" / "static" / "app.js"
APP_CSS = ROOT / "server" / "static" / "app.css"

POPPY = "/plant/papaver-somniferum"
SURVIVORS = 259          # rows the committed result renders; the file is frozen
WITH_CAVEATS = 94        # of those rows, the ones carrying a caveat beside the verdict
FAMILY_MARKED = 16       # marked because their skeleton family contains an approved drug
STRONG_AND_MARKED = 4    # of those, the ones whose own measured evidence is strong anyway


def as_rendered(text: str) -> str:
    """One of our strings as Jinja's autoescaping writes it into the markup.

    markupsafe is Jinja's own escaper, so this cannot drift from the templates:
    26 caveats hold an apostrophe ("COCONUT's"), which reaches the page as
    `&#39;` and would make a naive substring assertion pass or fail for the
    wrong reason.
    """
    return str(escape(text))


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


def test_the_schema_constant_is_version_two():
    assert SCHEMA == "pharmakon/result/2"


def test_a_schema_1_file_is_refused_not_half_rendered(tmp_path):
    """Poppy's committed file is schema 1 today. Rendering it against schema-2
    expectations would show blanks where numbers belong."""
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
    assert "old-plant" in listed.text and present.UNREADABLE_RESULT in listed.text
    refused = client.get("/plant/old-plant")
    assert refused.status_code == 500
    assert "pharmakon/result/1" in refused.text and SCHEMA in refused.text
    assert '<tbody class="compound"' not in refused.text


def test_an_address_the_app_does_not_serve_gets_our_words_not_the_frameworks():
    """Starlette's "Not Found" is a status phrase, not copy anybody wrote."""
    r = client.get("/no-such-page")
    assert r.status_code == 404
    assert present.REFUSALS[404] in r.text and "Not Found" not in r.text


def test_the_static_files_are_served_from_the_repository_not_a_cdn():
    """A blocked CDN must not be able to change what the page says, so there is
    no CDN: both assets are files in this repository."""
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    for path in TEMPLATES:
        source = path.read_text("utf-8")
        assert "cdn" not in source.lower()
        # No remote asset of any kind: every src and href is local or a citation
        # inside a view model, never a script or a stylesheet fetched at render.
        assert not re.search(r'(src|rel="stylesheet"[^>]*href)="https?://', source)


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
    r'\b(title|alt|placeholder|label|summary|value|download|content|aria-[\w-]+)\s*=\s*"'
    r'([^"]*)"')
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
]


@pytest.mark.parametrize("injection", TEMPLATE_INJECTIONS)
def test_the_template_guard_catches_each_way_round_it(injection):
    """Proof by injection, as for the repr shapes: the hostile edit goes into the
    real template and the guard has to name it."""
    source = (TEMPLATE_DIR / "plant.html").read_text("utf-8")
    assert _template_violations(source) == []
    assert _template_violations(source + injection), injection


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
                "alert(", "eval(", "new Function")
# An assignment to anything a reader can read, by `=` or by `+=`. `hidden` and
# `dataset` are not here on purpose: hiding a row is this file's whole job.
JS_WRITE = re.compile(r"\b(textContent|innerText|outerText|nodeValue|innerHTML|value|title"
                      r"|alt|label|placeholder|src|href)\s*\+?=[^=]")
# Every string literal in the file, one at a time, because a pattern that
# allowed itself to run from one literal into the next would report the code
# between them and find a sentence in every file.
JS_STRING = re.compile(r"\"([^\"\\\n]*)\"|'([^'\\\n]*)'")


def _script_violations(source: str) -> list[str]:
    source = _without_comments(source)
    bad = [f"forbidden: {f}" for f in FORBIDDEN_JS if f in source]
    bad += [f"writes text: {m.group(0)!r}" for m in JS_WRITE.finditer(source)]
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
    assert _script_violations(APP_JS.read_text("utf-8")) == []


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


def _style_violations(source: str) -> list[str]:
    source = _without_comments(source)
    bad = [f"writes text onto the page: {m.group(0)!r}" for m in CSS_CONTENT.finditer(source)]
    bad += [f"styles a row by the claim it carries: {m.group(0)!r}"
            for m in CSS_CLAIM.finditer(source)]
    return bad


def test_the_stylesheet_writes_no_words_and_judges_no_row():
    """Colour applied by verdict is a second verdict: it would be read as one,
    it would be written here rather than in present.py, and nothing would catch
    it drifting from the Python. [hidden] is the one attribute this file selects
    on, and it carries no value."""
    assert _style_violations(APP_CSS.read_text("utf-8")) == []


STYLE_INJECTIONS = [
    '.caveat::after { content: " (probably fine)"; }',
    'tbody.compound[data-verdict="APPROVED DRUG"] { background: #e8f5e9; }',
    '[data-measured="no"] .headline { opacity: 0.5; }',
    'tbody[data-verdict^="APPROVED"] td { font-weight: 700; }',
    '.name::before { content: "* "; }',
]


@pytest.mark.parametrize("injection", STYLE_INJECTIONS)
def test_the_stylesheet_guard_catches_each_way_round_it(injection):
    source = APP_CSS.read_text("utf-8")
    assert _style_violations(source) == []
    assert _style_violations(source + "\n" + injection), injection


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


def _page_with_template_edited(tmp_path, monkeypatch, old: str, new: str) -> str:
    """The real route and the real view, with one edit to plant.html.

    The templates are copied so the repository's own are never touched, and the
    app's `templates` is swapped for one reading the copy.
    """
    directory = tmp_path / "templates"
    shutil.copytree(TEMPLATE_DIR, directory, dirs_exist_ok=True)
    target = directory / "plant.html"
    source = target.read_text("utf-8")
    assert old in source, f"plant.html no longer contains {old!r}"
    target.write_text(source.replace(old, new), "utf-8")
    mutated = Jinja2Templates(directory=directory)
    mutated.env.undefined = StrictUndefined
    monkeypatch.setattr("server.app.templates", mutated)
    response = client.get(POPPY)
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
    marked = [v for v in present.plant_view(poppy)["rows"]
              if any("NOT a new lead" in c for c in v["verdict"]["caveats_beside"])]
    assert len(marked) == FAMILY_MARKED
    strong = [v for v in marked if v["verdict"]["verdict"] in
              ("APPROVED DRUG", "MEASURED ACTIVITY, NOT A DRUG")]
    assert len(strong) == STRONG_AND_MARKED
    for v in marked:
        assert as_rendered(next(c for c in v["verdict"]["caveats_beside"]
                                if "NOT a new lead" in c)) in outside_details


def test_the_two_columns_sit_under_separate_heading_groups(page):
    """Three column groups, and no fourth holding a figure made out of two of
    them. The headings themselves say where each column's numbers came from."""
    groups = re.search(r'<tr class="groups">(.*?)</tr>', page, flags=re.DOTALL).group(1)
    assert groups.count("<th") == 3
    assert as_rendered(present.DRUG_LIKENESS_HEADING) in groups
    assert as_rendered(present.ACTIVITY_HEADING) in groups
    assert re.search(r'(data-|class=")[^"]*(score|band|grade|rank)', page) is None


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


def test_a_row_without_a_verdict_says_so_rather_than_showing_an_empty_cell(
        monkeypatch, tmp_path):
    """Every poppy survivor carries a verdict, so this is the schema's edge and
    not the data's: a row whose verdict is missing is a gap in the result, and
    the page names it as one instead of rendering a blank."""
    result = _one_compound_result(c_with_state("measured"))
    del result["compounds"][0]["verdict"]
    result["verdict_tally"] = {}
    text = _serve(monkeypatch, tmp_path, result)
    assert present.PAGE["no_verdict"] in text
