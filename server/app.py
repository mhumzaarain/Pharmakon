"""The page: a local FastAPI app that renders one committed result.

    GET  /                      the search box, and the plants a result file exists for
    POST /search                a typed name, resolved against those result files
    GET  /search                a bookmarked search URL, sent back to the box (303)
    GET  /plant/{slug}          that plant's verdicts, with the evidence underneath
    GET  /plant/{slug}/{id}     one compound of it, and what its verdict rests on

The spec's route table names sixteen routes. This build registers five of them
-- the four above that the table names, plus the `/static` mount. `GET /search`
above is a sixth that the table does not name: it exists so that reloading a
POST URL redirects rather than 405s. The other eleven routes are deferred; they
need the network, and they belong to three later plans: plan 3 `compound-live`
(the compound routes and keep/discard), plan 4 `plant-names` (`/disambiguate`,
with tiers 2-3) and plan 5 `plant-jobs` (the job machinery).

tests/test_app.py holds all eleven in a named
DEFERRED set with the spec line that defers each, so a route that is neither
registered here nor declared there fails the suite -- the assertion whose
absence let `/` ship with no search box at all. "Five more" was right against
the retired nine-route table and counted nothing in the current one.

Start it with `uv run uvicorn server.app:app --port 8000`.

Two rules shape every line below.

**Nothing here formats anything.** A route loads a result from disk, hands it to
`present.plant_view`, and passes the view model to a template. Every string a
reader sees was built in present.py -- the same strings `chain.render()` prints,
so the terminal and the browser cannot say different things about one compound.
The templates place those strings and compute nothing; tests/test_app.py proves
it by stripping the markup out of every template and asserting that no prose is
left in them.

**No request touches the network.** This module imports `load_result`, `slug`
and `RESULTS_DIR` from chain.py and nothing else from it: not `fetch`, not
`run_chain`, not a step function. A result file on disk is the only input, and
`live=False` says so on every page, because an upstream outage must never be able
to look like absence of data. The compound route reads the same file the plant
route does and asks nobody anything: clicking through to the evidence is a
different view of a result already on disk, not a second lookup.

The search route keeps the same rule. `names.resolve_committed` compares the
typed name against the entries `_available()` built from those files, and
`urllib.parse.parse_qsl` reads the submitted form out of the request body --
string handling, which is the only part of `urllib` reachable here. A name this
build cannot resolve is answered with a sentence about this checkout, never a
lookup: the tiers that would ask GBIF are plan 4 `plant-names` and are not here.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import StrictUndefined
from starlette.exceptions import HTTPException as StarletteHTTPException

from server import present
from server.chain import RESULTS_DIR, SchemaMismatch, load_result, slug
from server.names import resolve_committed

HERE = Path(__file__).resolve().parent

app = FastAPI(title=present.PAGE["title"], docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

templates = Jinja2Templates(directory=HERE / "templates")
# A missing or misspelled field raises instead of rendering empty. A blank where
# a count belongs is the failure mode this whole tool is written against, and
# Jinja's default would print one silently.
templates.env.undefined = StrictUndefined


def _results_dir() -> Path:
    """Where the committed results live, read per request.

    A module-level copy would freeze the directory at import time, which is also
    what makes it untestable; this way a test can point the app at a temporary
    directory, and a newly committed plant appears without a restart.
    """
    return RESULTS_DIR


def _available() -> list[dict]:
    """Every committed result file, listed whether or not it can be rendered.

    A file this build cannot read is named and labelled, never skipped: a plant
    quietly missing from the list would be the silent failure `SchemaMismatch`
    exists to make loud.
    """
    out = []
    for path in sorted(_results_dir().glob("*.json")):
        try:
            result = load_result(path)
        except (SchemaMismatch, json.JSONDecodeError, OSError) as e:
            out.append({"slug": path.stem, "ok": False,
                        "text": present.unreadable_result(f"{path.name}: {e}")})
            continue
        out.append({"slug": path.stem, "ok": True, **present.result_entry(result)})
    return out


def _result_path(name: str) -> Path | None:
    """The file for one slug, or None when there is no such plant.

    `slug(name) != name` rejects anything that is not already a slug, which also
    makes "../../secrets" unreachable: the route reads one directory and no
    constructed path can leave it.
    """
    if not name or slug(name) != name:
        return None
    path = _results_dir() / f"{name}.json"
    return path if path.is_file() else None


def _context(request: Request, **extra) -> dict:
    return {"request": request, "page": present.PAGE, **extra}


def _index(request: Request, *, search: dict | None = None, error: str | None = None,
           status_code: int = 200) -> HTMLResponse:
    """The index: the search box, the plants, and whatever else has to be said.

    Every render of this page goes through here -- the box itself, a search that
    did not land on one plant, and a refused request -- so none of them can come
    to show a different page. `search` and `error` are always passed, never
    defaulted in the template: StrictUndefined would raise on a missing one, and
    a template that asked whether a key exists is a template deciding something.
    """
    return templates.TemplateResponse(
        request, "index.html",
        _context(request, title=present.page_title(), plants=_available(),
                 error=error, search=search),
        status_code=status_code)


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return _index(request)


URLENCODED = "application/x-www-form-urlencoded"


def _typed_name(body: bytes, content_type: str) -> str | None:
    """The `q` field of a submitted form, or None when the body cannot be read.

    `request.form()` would be the obvious call and is not used: Starlette asserts
    `python-multipart` is installed before it looks at the content type, so a
    one-field form would cost this project a dependency it needs for nothing.
    `parse_qsl` is the standard library's own reader for the encoding an HTML
    form posts by default -- `urllib.parse` splits strings and cannot open
    anything, which is the only property of it this module cares about.

    None is a THIRD answer and not a blank one. A body this route cannot read
    means something arrived and was not understood, which is a fact about the
    submission; returning "" would have the page say "no plant name was typed",
    which is a claim about the reader, and may be false. The same rule that
    keeps "no data", "no activity" and "an outage" apart (review finding 3).
    """
    if not body:
        return ""
    if content_type.split(";")[0].strip().lower() != URLENCODED:
        return None
    fields = parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)
    if not fields:
        return None
    return next((value for name, value in fields if name == "q"), "")


@app.post("/search")
async def search(request: Request) -> Response:
    """A typed plant name, resolved against the committed results and nothing else.

    The spec's `POST /search` is "a typed name -> tier 1/2/3 resolution". Tiers 2
    and 3 and the curated alias table are plan 4 `plant-names` and need the
    network; what is here is the tier that does not, and
    `names.resolve_committed` is the whole of it. The `await` is for this
    request's own form body and nothing else: no socket is opened, no chain step
    is imported, and the result files on disk are the only thing consulted.

    One exact match REDIRECTS, 303, rather than rendering the plant here. The
    bookmarked URL stays the one the page is served from, and the box does not
    become a second renderer free to disagree with `/plant/{slug}` about the same
    committed file.

    Everything else renders this same index, status 200. A name that matched
    nothing is NOT a 404 and does not go through the refusal handler: the plant
    may well exist, this build has not run it, and those are different claims --
    the sentence `present.no_search_match` builds says which one this is.

    A body this route cannot read IS a refusal, and a different one again: it is
    the only path here that raises, because nothing was searched and nothing was
    typed as far as this build can tell. Saying either of those instead would be
    a third claim collapsed into one of the first two.
    """
    typed = _typed_name(await request.body(), request.headers.get("content-type", ""))
    if typed is None:
        raise HTTPException(400, present.UNREADABLE_SUBMISSION)
    entries = _available()
    found = resolve_committed(typed, entries)
    if found["kind"] == "exact" and len(found["matches"]) == 1:
        return RedirectResponse(present.plant_url(found["matches"][0]["slug"]), status_code=303)
    return _index(request, search=present.search_view(found, [e["slug"] for e in entries]))


@app.get("/search")
def search_url_reloaded() -> Response:
    """A bookmarked or reloaded /search, sent back to the box.

    A 405 here would be the framework telling a reader their bookmark is "not
    something this page does", when what they want -- the search box -- is one
    redirect away.
    """
    return RedirectResponse("/", status_code=303)


def _result(name: str) -> dict:
    """The committed result for one slug, or the refusal a reader should see.

    Both page routes load through this, so they cannot come to differ about what
    a missing plant or a stale file means: a compound page that half-rendered a
    schema-1 file would be the same failure as a plant page that did.
    """
    path = _result_path(name)
    if path is None:
        # Names what does exist, in the same sentence: a 404 here is a typo, not
        # a dead end.
        raise HTTPException(404, present.unknown_plant(name, [p["slug"] for p in _available()]))
    try:
        return load_result(path)
    except SchemaMismatch as e:
        # Refuse rather than half-render. A stale file has no headlines and no
        # aggregates, and a page showing blanks where counts belong would carry
        # this tool's authority with none of its evidence.
        raise HTTPException(500, str(e)) from e


@app.get("/plant/{name}", response_class=HTMLResponse)
def plant(request: Request, name: str) -> HTMLResponse:
    # live=False: this result came off the disk, and the page says so.
    view = present.plant_view(_result(name), live=False, plant=name)
    return templates.TemplateResponse(
        request, "plant.html",
        _context(request, title=present.page_title(view["header"]["query"]), view=view,
                 columns=present.drug_likeness_columns(),
                 filters=present.filter_options(view["rows"])))


@app.get("/plant/{name}/{identifier}", response_class=HTMLResponse)
def compound(request: Request, name: str, identifier: str) -> HTMLResponse:
    """One compound's own page: the verdict, and the records it was read off.

    The identifier is matched against the result's own compounds and is never
    joined to a path, so there is nothing here for a hostile one to reach; the
    plant slug goes through `_result_path` exactly as it does above.

    Every compound in the file is reachable, not only the 259 survivors: a
    compound the local filter dropped before ChEMBL says that about itself, and
    a page that 404'd on one would be this tool hiding its own filtering.
    """
    result = _result(name)
    found = next((c for c in result["compounds"] if c["identifier"] == identifier), None)
    if found is None:
        raise HTTPException(404, present.unknown_compound(identifier, result["query"],
                                                          len(result["compounds"])))
    view = present.compound_page_view(result, found, name, live=False)
    return templates.TemplateResponse(
        request, "compound.html",
        _context(request, title=present.page_title(view["compound"]["label"]), view=view))


@app.exception_handler(StarletteHTTPException)
def http_error(request: Request, exc: StarletteHTTPException) -> HTMLResponse:
    """Any refused request, rendered as the index with the reason on it.

    The list of plants is the answer to most of them, so it is shown rather than
    described, and the reason is the message the route raised -- never a
    traceback, and never an empty page.

    A search that matched nothing does NOT come through here: it is a 200 with a
    sentence about this checkout, because "this build has not run that plant" and
    "this request was refused" are different claims.
    """
    return _index(request, error=present.refusal(exc.status_code, exc.detail),
                  status_code=exc.status_code)
