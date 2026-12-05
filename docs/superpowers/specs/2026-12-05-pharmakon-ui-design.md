# Pharmakon UI — design

**Date:** 2026-12-05
**Status:** approved 2026-12-05
**Branch to build on:** `chain-steps-1-4` (one commit ahead of `main`)

---

## Intent and the why

Pharmakon asks several public databases, in a fixed order, what is known about
the compounds in one plant, and reports which look like drug candidates, which
already are drugs, and what each verdict rests on. Steps 1–4 of that chain work
today and are committed. **There is still nothing a person can look at.**

This project builds the first thing a person can look at: a local page, started
by one command, with a search box. The person types a plant name and sees
verdicts with the evidence underneath. They never run a script, never pick a
database, never write a query.

Two things drive every decision below.

**The verdict rules are the product.** The tool exists because it refuses to
overstate evidence: drug-likeness and measured activity are never merged into
one score, "no data" is never reported as "no activity", connectivity-only
evidence may not claim a compound is active, and an upstream outage is never
shown as absence of data. A UI that quietly breaks one of those rules is worse
than no UI, because it would carry the same authority with none of the care.

**Watching the databases answer is part of what the tool teaches.** When a plant
has not been run before, the page shows GBIF answering, then COCONUT, then
ChEMBL, then UniProt, with what each returned as it arrives. Not a spinner. The
sequence *is* the explanation of where the evidence came from.

Steps 5 (Reactome) and 6 (ClinicalTrials.gov) are **postponed, not cancelled**.
Nobody needs a pathway lookup to get value from "here is what is in this plant
and what is known about it".

## Goals

1. One command starts a local server; a search box accepts a plant name.
2. A plant with a committed result renders immediately, with no API calls.
3. A plant without one runs the chain in a background thread and streams each
   database's answer as it arrives.
4. Verdicts first; evidence underneath, on click.
5. **The page can justify its own verdict from committed data alone.** Anything
   the verdict logic consumed must be representable, or the evidence trail is
   decorative. This is the governing rule for the result schema.
6. Drug-likeness and measured activity as two separate columns, never merged.
7. An ambiguous name produces a **choice, never a guess**, and never a dead end.
8. Typing a compound name ("morphine") searches the committed results and shows
   which plants contain it and the verdict it earned in each.
9. Five plants ship pre-run and committed: opium poppy, white willow, turmeric,
   aloe, foxglove.
10. `pyproject.toml` + `uv.lock` replace `requirements.txt`; CI runs ruff; tests
    exist for `chain.py`.

## Non-goals

- Any hosted deployment, public URL, or deployment target. This is clone-and-run.
- Steps 5 and 6.
- Running a compound through the live chain (see "Compound entry", below).
- Accounts, user data, a database, or persistence beyond files on disk.
- A static single-file export. Approach A makes it nearly free later; it is not
  built now.
- Client-side rendering of verdicts, columns, or caveats. See Approaches.

## Anti-goals

Things that would make this a failure even if it worked.

- **Showing someone the wrong organism.** If a person types "turmeric" and the
  page confidently shows *Penares turmericolor*, a sponge, everything below it
  on the page is discredited. Taking search result #1 is the one thing never done.
- **A second implementation of the verdict rules.** Any arrangement where the
  two-column rule, the class-level `4*` marker, or the caveat text is decided in
  both Python and JavaScript. They would drift apart with nothing to catch it.
- **An outage rendered as a finding.** `ChEMBL DID NOT ANSWER` must remain
  visibly distinct from `NOTHING MEASURED` in the UI, as it is in the CLI.
- **A committed `.cache/`.** One plant's raw responses are 40 MB. Five plants
  would be ~200 MB of HTTP bodies in git. Only the small per-plant result JSON
  (~600 KB) is committed.
- **An ambiguous name that blocks the user.** They always have a way forward; it
  just has to be their choice.

## Constraints

- **Clone and run, two commands.** `uv sync`, then one run command. Someone sees
  real output within two minutes of cloning, having fetched nothing.
- **No broker, no database server.** Celery needs Redis or RabbitMQ; Procrastinate
  needs PostgreSQL. Both were ruled out for this reason. A background thread
  writing progress is enough for one user running one plant.
- **No CDN dependency.** Assume any CDN may be blocked; every dependency must
  fail soft. No framework fetched at runtime.
- **uv stays**, and is the packaging tool. Python 3.13 locally; floor at 3.11.
- **Public APIs only, politely.** GBIF, COCONUT, ChEMBL, UniProt, PubChem,
  UniChem. No keys. Responses cached on disk by sha256 of the request.

## Current state

What exists on `chain-steps-1-4`:

```
server/chain.py        1,074 lines, steps 1-4 + verdicts + CLI rendering
data/results/*.json    one committed result (opium poppy, 619 KB)
.cache/                raw API bodies, 40 MB for one plant, gitignored
scripts/               fixture recovery from a dead Neo4j pipeline
data/recovered|normalised/   test fixtures only
README.md              findings first, then installation
```

`chain.py` is importable (`if __name__ == "__main__"` guarded). Its shape:

- `fetch(step, database, url, body)` — disk cache, 2 attempts, circuit breaker
  after 4 consecutive failures, appends to a module-level `CALLS` ledger, writes
  per-call progress to **stderr** via `_progress()`.
- `step1_gbif`, `step2_coconut`, `step3_molecules/activities/targets`,
  `measured_activity`, `step4_uniprot`, `verdict`.
- `build_result(...)` → the committed JSON (schema `pharmakon/result/1`).
- `render(result, show, top, live)` → **prints** to stdout.
- `run_chain(name, show_names)` → `build_result`.
- `main()` → loads committed JSON or runs live, then `render`.

Three facts about the existing code that this project must work around:

1. `CALLS` and `_consecutive_failures` are **module-level mutable state**. Two
   concurrent chain runs in one process would corrupt each other's ledger.
2. `_progress()` writes to stderr. Streaming to a browser needs those events as
   data, not text on a file handle.
3. `render()` prints. Templates need the data, not side effects.

## Approaches

Three ways to build the page were considered. The person chose **A**.

**A. Server-rendered HTML, vanilla JS for interaction only.** Python formats
every verdict, column, marker and caveat — the same code path the CLI exercises.
The browser displays strings it was handed. One implementation of the
honesty-critical presentation; the CLI and the page can never disagree.
*Cost:* a 259-row table is roughly 300 KB of HTML.

**B. Static page + JSON API, all rendering in JavaScript.** The committed result
file is already shaped like an API response and could be served as-is. Fast, and
the artifact does double duty. *Rejected:* it puts the two-column rule, the `4*`
class-level marker and the caveat text in two languages. Those rules are the
product, and nothing would catch them drifting apart.

**C. Hybrid — server-rendered shell, JSON for the big table.** *Rejected:* it
splits the formatting too, producing B's duplication for exactly the rows where
it matters most.

Two additions the person specified, which remove most of A's cost:

1. **Each row carries `data-` attributes** for its verdict, evidence level,
   species, drug-likeness band and flags. Filtering toggles visibility in the
   browser — instant, no round trip, and **no formatting logic in JS**. JS shows
   and hides; Python decides what every string says. A's single source of truth,
   B's responsiveness.
2. **A ages better.** Dumping a rendered template to a file later gives a
   shareable single-plant page with no server. Not built now; a reason to prefer A.

## Name resolution — three tiers

The front door, and the first thing the tool teaches. Established by probing the
live API; the probe results are recorded here because they determine the design.

**GBIF's `/species/match` does not resolve common names at all.** "opium poppy",
"turmeric", "foxglove", "white willow" all return `matchType: NONE`.

### Tier 1 — curated alias table (the mechanism, not a convenience)

A hand-checked file in the repo mapping common name → accepted scientific name.
Roughly 50–100 rows: the five pre-run plants plus the obvious medicinal ones.

This is **not** a convenience layer over a working search. It is the only thing
that answers common names reliably, because GBIF's full-text search ranks the
right answer out of sight:

| typed | plant hits | what GBIF's search returns first | where the right answer is |
|---|---|---|---|
| `turmeric` | 14 | *Berberis aristata* | *Curcuma longa* **not in top 5** |
| `foxglove` | 92 | *Digitalis ferruginea* | *D. purpurea* **not in top 5** |
| `aloe` | 1,363 | *Aloestrela suzannae* | a pick-list is meaningless at this size |
| `opium poppy` | 1 | *Papaver somniferum* | correct |

The table is a **stated editorial decision — versioned, auditable, and
attributed as such in the README**, not a guess. Format: TSV, because it diffs
one row at a time and anyone can extend it without learning a schema.

```
# data/plant_aliases.tsv
# common name <TAB> accepted scientific name <TAB> note
turmeric	Curcuma longa	rhizome; GBIF text search ranks Berberis aristata first
foxglove	Digitalis purpurea	D. ferruginea outranks it in GBIF search
white willow	Salix alba	homonym: see Salix alba (Crawford, 1914), a sea squirt
```

A tier-1 hit goes straight to GBIF `/species/match` on the scientific name, and
the page states that an alias was applied and which.

### Tier 2 — GBIF match, with an agreement rule

`/species/match?verbose=true&name=...` exposes `alternatives`. When the match
returns `NONE` because of multiple equal matches, examine them: **if every
candidate resolves to the same accepted name**, that is a duplicate-backbone
artifact, not real ambiguity. Accept it, and note which checklists disagreed.
Only genuinely different taxa go to tier 3.

The rule is correct and worth building, but it **fires rarely** — and *Salix
alba*, the case it was named for, is not one of them:

```
7882712  Salix alba (Crawford, 1914)  ACCEPTED  Polycitoridae  -> Salix alba
5372513  Salix alba L.                ACCEPTED  Salicaceae     -> Salix alba
8042646  Salix alba Kern.             SYNONYM   Salicaceae     -> Salix hexandra
8397355  Salix alba Thunb.            SYNONYM   Salicaceae     -> Salix gracilistyla
```

Four candidates, **three different accepted names**, and Polycitoridae is a
**sea squirt** — an animal sharing the willow's exact binomial. So the agreement
rule correctly declines to auto-accept and sends this to tier 3. This is the
documentation demo: it makes the point better than turmeric does, and it proves
the `kingdom=Plantae` filter is load-bearing **for scientific names too**, not
only common ones.

### Tier 3 — disambiguation, shown to the user

List the candidates with scientific name, family, rank and kingdom, and say
plainly why we are asking:

> GBIF returned 4 equally good matches for "Salix alba". Common and scientific
> names are both ambiguous — pick the organism you mean.

The user chooses. **The chain does not start until they do.**

- Filter `/species/search` by `kingdom=Plantae` (`highertaxonKey=6`) and
  `rank=SPECIES`. That alone removes *Penares turmericolor*, since a sponge is
  not a plant.
- **Do not filter by status.** A synonym is a valid thing to type, and resolving
  it to its accepted name is exactly step 1's job.
- **Cap the list and state how many were hidden** — "showing 10 of 1,363" —
  rather than paginating. When the count is large enough to make the list
  useless, say that plainly and suggest a scientific name instead.
- **Tolerate `canonicalName: null`**; it occurs in real search results.

Treat the disambiguation screen as a **feature, not a failure path**. Showing
the sea squirt next to the willow demonstrates why step 1 exists better than any
explanation would.

## Architecture

### The view-model layer — where the single source of truth lives

The rule "Python decides what every string says, JS only shows and hides" needs
somewhere to live. Jinja templates doing their own formatting would be
formatting in the template, which is the same drift problem as B in a different
file.

So: a new module **`server/present.py`** turns a result dict into **view
models** — plain dicts whose values are already-formatted strings plus the
`data-` attribute values. Both consumers use it:

```
                    server/present.py
                   (all formatting, once)
                    /                \
       chain.py render()          Jinja templates
        (CLI, prints)              (page, displays)
```

Templates iterate view models and place strings. They make no decisions about
what may be claimed. `render()` in `chain.py` is refactored to consume the same
view models, so **the CLI output is the test oracle for the page**: if a string
is right in the terminal it is right in the browser, because it is the same
string.

This is the load-bearing structural decision of the project. It is what makes
approach A's guarantee real rather than aspirational.

### The evidence trail — result schema `pharmakon/result/2`

**Governing rule: commit what the verdict was computed from, not a sample of
it.** The page must be able to justify its verdict from committed data alone.
Mirroring ChEMBL is explicitly not the goal — link out for that.

Checked against the code: every field `verdict()` reads (`state`,
`screening_only`, `top_is_screening`, `proteins_with_potency`, `max_phase`,
`best`, `forms`, `match`, `pains`, `qed`, and the top-level `drug_skeletons`
sibling map) is **already** committed. So the rule holds for the verdict itself
today. What fails it is the *justification*: `screening_only` and
`top_is_screening` are booleans a reader cannot audit, and three records are
"enough to show a result and not enough to show a pattern".

Three changes, all computed over the **full** activity data at build time and
stored as numbers.

**1. Aggregates the verdict actually used.** New per-compound block:

| field | status today |
|---|---|
| single-protein target count | exists (`proteins_tested`) |
| how many have a pChEMBL value | exists (`proteins_with_potency`) |
| how many at ≤ 1 µM | exists (`proteins_at_1uM_or_better`) |
| **best quantified non-screening value + its assay type** | **new** |
| **species breakdown** (human / rat / mouse / other) | **new** |
| **assay-type breakdown** (screening vs quantified) | **new** |
| **connectivity class contains an approved drug** | **new** (explicit; was only derivable from `forms[].max_phase`) |

The non-screening value is the one that changes a verdict's meaning. Papaverine's
headline number is pChEMBL 8.55 from a `Potency` screening assay; its best
*quantified* value is 7.77 IC50 against human PDE10A. Storing both lets the page
show the comparison that actually decides whether it is an artifact, instead of
asserting it through a boolean.

**2. Top 10 potency records, not 3**, with the UniProt entries those cite. Three
shows a result; ten shows whether activity clusters on one target family or
scatters across unrelated ones — which is the artifact question in visual form.
Expect the committed file to grow from ~500 KB to roughly 1 MB per plant, and the
retained protein count from 86 to perhaps 200–250 of 439. Verify at build time;
if a plant's file passes ~2 MB, report it rather than silently trimming.

**3. A link out to the full ChEMBL compound record.** Already available per form.

**Self-explaining verdicts.** The justification sentence is generated from those
aggregates and states the numbers that triggered it:

> **Probable assay artifact** — 165 single-protein targets, 39 with potency
> values, best value from a screening assay.

This becomes a `headline` field on the verdict, built in `present.py` from the
aggregates and used by both the CLI and the page. It is the point of the
drill-down and costs almost nothing. The existing `because` / `caveats` lines
stay underneath it.

**Consequence for sequencing.** This is a schema version bump, so **all five
plants must be built under schema 2** — opium poppy included. Poppy re-runs
cheaply because its 40 MB cache is warm and the aggregates are recomputed from
cached responses with no new HTTP calls. The schema must therefore be final
**before** the four fresh pre-runs, which are the long pole.

### Concurrency and streaming

`CALLS`, `_consecutive_failures` and the stderr progress channel are
module-level. The web app must not share them across runs.

- **One run at a time.** A single worker thread, with a lock: a second search
  for an un-run plant while one is in flight is told a run is in progress and
  offered the plant already running. One user, one plant.
- **Run state must be reset, not merely serialised.** An earlier draft of this
  document claimed the lock "avoids reworking the ledger into per-run state".
  That was wrong, and the builder check caught it. Verified in the code:
  - `CALLS` (chain.py:55) is appended by `fetch()` and **never cleared**, and
    `build_result` (chain.py:730) summarises *all* of it. In a long-lived server
    process, plant #2's committed JSON would carry plant #1's call ledger —
    false provenance in a file whose entire purpose is traceable provenance.
  - The breaker check (chain.py:77) `return`s **before** the reset at
    chain.py:110, so `_consecutive_failures` never recovers in-process. One
    ChEMBL outage would make every subsequent plant report
    `ChEMBL DID NOT ANSWER` for the lifetime of the server.

  Fix: a `reset_run_state()` called at the start of each run, inside the lock,
  clearing `CALLS` and `_consecutive_failures`. Serialisation makes this sound —
  only one run can be mutating them. Threading a run context through every
  `fetch()` call site is the more thorough fix and remains available; a
  subprocess per run is ruled out, because a `queue.Queue` sink cannot cross a
  process boundary and the whole SSE transport would have to change.
- **A cost gate after step 2, and a cancel route.** Steps 1–2 are cheap and
  reveal the compound count; step 3 is where the time goes. Above a threshold
  (400 compounds) the run pauses and asks before calling ChEMBL, quoting the
  count and an estimate. `POST /cancel/{run_id}` sets a flag checked between
  calls. Without this, one stray search for a few-thousand-compound plant holds
  the only worker for half an hour and every other visitor is locked out.
- **The gate is web-only; the CLI needs a bypass.** Turmeric is 645 compounds
  and aloe is 494 — **both above the 400 threshold**, so as first drafted two of
  the five pre-runs would stall waiting for an answer nobody is there to give.
  The pre-runs are unattended. So `chain.py` gains a flag (`--yes`) that
  proceeds without asking, the gate applies only to the interactive web path,
  and the pre-run commands pass it.
- **Progress as events, not text.** `fetch()` gains an optional sink (a
  `queue.Queue`) alongside `_progress`; when present, each call appends a
  structured event (step, database, status, ms, cache-or-live, and a short
  human-readable line). Default behaviour is unchanged, so the CLI is untouched.
- **Server-Sent Events** carry those to the browser over `GET /events/{run_id}`.
  SSE, not WebSockets: one direction, text, and it reconnects by itself.
- **Step boundaries are events too**, so the page can show "GBIF answered:
  *Papaver somniferum* ACCEPTED" and then move to COCONUT. What each database
  returned, as it arrives — not a spinner.
- A run that finishes writes `data/results/<slug>.json` and the page then renders
  from it, by exactly the path a committed result takes. **The live path and the
  committed path converge** before anything is displayed; there is one renderer.
- If the user closes the tab, the thread keeps going and the result is still
  written. Reopening the page shows it.

### Routes

```
GET  /                       search box; lists the plants that ship ready
POST /search                 a typed name -> tier 1/2/3 resolution
GET  /plant/{slug}           render a committed result (no API calls)
GET  /plant/{slug}/{cid}     one compound's evidence (also the click target)
GET  /disambiguate?q=        tier 3 candidate list
POST /run                    start a chain run; returns a run_id
GET  /events/{run_id}        SSE progress stream
GET  /compound?q=            search committed results for a compound name
GET  /static/*               one CSS file, one JS file, no CDN
```

### Compound entry — scoped to searching committed results

Running a compound through the live chain is **not** nearly free, so it is cut.
Fourteen sites in `chain.py` need `identifier`, `organism_count` or the COCONUT
skeleton, and `drug_skeletons` is derived from the plant's **sibling** compounds.
Without a sibling set, `PRECURSOR TO A KNOWN DRUG` and the "NOT a new lead"
caveat become unreachable — **two of seven verdicts would silently change
meaning**, which is precisely the anti-goal above.

What is nearly free, and answers the real question: typing "morphine" resolves
the name to an InChIKey (PubChem, or the `resolved_names` map already stored in
each result file) and searches the committed results on the InChIKey
connectivity block, showing which plants contain it and the verdict it earned in
each. Zero new chain code; verdicts keep their meaning.

### Pre-running the five plants

| plant | scientific name | COCONUT rows | GBIF |
|---|---|---|---|
| opium poppy | *Papaver somniferum* | 366 | ACCEPTED, done |
| white willow | *Salix alba* | 74 | **`NONE` — needs tier 2/3** |
| turmeric | *Curcuma longa* | 645 | ACCEPTED |
| aloe | *Aloe vera* | 494 | ACCEPTED |
| foxglove | *Digitalis purpurea* | 217 | ACCEPTED |

Two costs to plan for:

- **Step 1 rejects *Salix alba* today.** `main()` stops on `matchType == NONE`.
  Tier 2/3 must exist before white willow can be pre-run at all.
- **Turmeric is the expensive one.** `COCONUT_ROW_PARTITION_LIMIT` is 1,200, so
  if the page-size sweeps fall short of 645 the one-row partition adds 645 calls
  on top. Expect tens of minutes and a few thousand cached responses. Run these
  sequentially, commit the JSON, and never the cache.
- **Poppy is re-run too**, under schema 2. Its cache is warm, so this costs no
  HTTP calls — the new aggregates are recomputed from cached responses.
- **Sequencing.** Schema 2, the usageKey path and the `--show` seed lists must
  all be final before the four fresh pre-runs begin. Those runs are the longest
  and least repeatable step in the project; everything that could force a re-run
  belongs in front of them. See **Build order**: poppy renders on the page
  first, then foxglove as the canary, and only then turmeric and aloe.
- **Turmeric (645) and aloe (494) are both above the gate threshold**, so their
  pre-run commands need `--yes`.

### Packaging, CI, tests

Specified without asking; included for completeness.

- **`pyproject.toml` + `uv.lock`** replace `requirements.txt`. Runtime deps:
  `rdkit`, `fastapi`, `uvicorn`, `jinja2`. Dev: `pytest`, `ruff`. Python ≥ 3.11.
  `requirements.txt` is deleted and the README's install line becomes `uv sync`.
- **`.github/workflows/ci.yml`** on push and PR: `uv sync`, `ruff check`,
  `pytest`. Ruff config in `pyproject.toml`; line length 100 to match the file.
- **Tests.** 1,074 untested lines is the real risk, and the parts worth testing
  are pure functions that need no network:
  - `verdict()` — every branch. The honesty rules live here: artifact before
    belief, `max_phase` 4 needing an exact match, connectivity-only never
    reaching the top tier, measured-but-weak never reported as "nothing
    measured", "NOT a new lead" when the skeleton family holds a drug.
  - `measured_activity()` — single-protein filtering, the range across a
    connectivity class, and that incomplete or unanswered input yields
    `ChEMBL DID NOT ANSWER` rather than an absence.
  - `primary_metabolite_reason()`, `drug_likeness()` — fixed SMILES in, fixed
    classification out.
  - Name resolution tiers, against **recorded** GBIF payloads (the four *Salix
    alba* alternatives, a turmeric search page) as fixtures. No network in tests.
  - `present.py` view models — that the two columns stay separate, that `4*`
    appears only at skeleton evidence level, and that caveats survive to output.
  - The committed opium-poppy result renders without calls — an end-to-end test
    that the shipped artifact and the renderer agree.

  Tests may land after the UI is visible, but they are **not optional**. The
  exception is phase 1 step 1 in the build order: `verdict()`,
  `measured_activity()` and the render snapshot come *before* the `present.py`
  refactor, because that refactor is what they exist to protect.

## File layout after this project

```
pyproject.toml            deps, ruff config          (new, replaces requirements.txt)
uv.lock                                              (new)
.github/workflows/ci.yml  ruff + pytest              (new)
server/chain.py           steps 1-4, verdicts, CLI   (modified: tiers, progress sink)
server/present.py         view models, all formatting (new)
server/app.py             FastAPI app and routes     (new)
server/names.py           three-tier name resolution (new)
server/templates/*.html   Jinja                      (new)
server/static/app.css|js  no CDN                     (new)
data/plant_aliases.tsv    curated, auditable         (new)
data/results/*.json       five committed results     (four new)
tests/*                   pytest, no network         (new)
docs/superpowers/specs/   this document              (new)
```

## Build order

Set by the person on approval. **The reason this project exists is that there is
nothing to look at, so the shortest path to something on screen comes first.**
The long pre-runs are hours; they are not spent until the renderer has proved it
can display a schema-2 file.

**Phase 1 — poppy on the page.** Nothing else until this is visible.

1. Tests for `verdict()` and `measured_activity()`, plus a **golden snapshot of
   the current opium-poppy render**. The refactor in step 3 needs something to
   break against, and the snapshot is the only thing that protects `render()`.
2. Schema 2 final: the aggregate block, top-10 records, explicit
   class-contains-approved-drug, the generated `headline`. Re-run poppy — no
   HTTP calls, its cache is warm — and confirm the committed file.
3. `present.py`, with `render()` refactored onto it. Snapshot must still pass,
   allowing for the new `headline` line.
4. FastAPI app, Jinja templates, static CSS/JS: `/` and `/plant/{slug}`
   rendering poppy from the committed file, with the two columns separate,
   click-through evidence, and `data-` attribute filtering.

**Phase 2 — foxglove as the canary.** Schema 2 is a one-way door and turmeric is
the expensive one, so the first *fresh* plant is the smallest reachable one. Run
*Digitalis purpurea* (217 rows) end to end, render it, and confirm the committed
file is right. If the schema is wrong it costs one short run instead of four long
ones.

> White willow is smaller still (74 rows) but is **not** the canary: it is the
> one plant that cannot run until tiers 2–3 exist, and those come after the page.
> Do not "optimise" by starting with it.

**Phase 3 — the rest, in any order that suits.** Turmeric and aloe pre-runs
(with `--yes`); tiers 2 and 3 plus the alias table, which unblocks white willow;
the 107-compound filtered view; compound search; packaging (`pyproject.toml`,
`uv.lock`, CI); the remaining tests.

## Decisions settled after the builder check

A reviewer planned from this document and reported eight places where a wrong
guess would matter. One was a real error in the design (run state, corrected
above). The rest are settled here as **my calls** — overrule any of them.

1. **A disambiguation choice enters the chain as a GBIF usageKey, not a name.**
   `step1_gbif(name)` only queries `/species/match?name=`, so handing
   `"Salix alba"` back after the user picked the willow over the sea squirt
   would reproduce the exact ambiguity they just resolved. So: `step1_gbif`
   takes an optional `usage_key` and fetches `/species/{key}` when given one;
   `run_chain` passes it through; the CLI gains `--usage-key`, without which
   white willow cannot be pre-run from the terminal at all. Step 1's output
   records which tier fired, any alias applied, the candidates considered and
   the chosen key — and that block is stored in the result JSON, so the audit
   trail survives a page reload and a bookmarked `/plant/<slug>` still shows how
   the name was resolved. Part of schema 2; must land before the pre-runs.

2. **The shared contract is semantic strings, not padded ones.** `row()` does
   `f"{label(c)[:24]:<24}"` — truncation and column padding are terminal
   artifacts and must not reach the page. `present.py` returns unpadded semantic
   strings; the CLI applies its own widths. The contract covers: verdict name
   and `headline`, every `because` and `caveat` line, `activity["state"]` text,
   the `4*` class-level marker, and the "ranges X to Y" line. A **golden
   snapshot test of the full opium-poppy render is written before the refactor**,
   because `verdict()` and `measured_activity()` tests do not protect `render()`,
   which is the thing being changed.

3. **`/compound?q=` may call PubChem on a miss, and says so on the page.** The
   `resolved_names` map is not a general index — it is populated only from
   `--show` at build time, and poppy's holds eight names. Each pre-run seeds its
   plant's well-known compounds through `--show`, the seeds live beside the
   aliases so they are auditable, and a name absent from every map costs one
   PubChem call, announced in the UI exactly as the CLI already announces it.
   This keeps "a fresh clone fetches nothing" true for the shipped plants while
   never dead-ending on an unseeded name.

4. **The 107 filtered-out compounds get their own view, with the rule that
   dropped each one.** They are two fifths of the rows and have no verdict,
   because nothing was ever measured for them; mixing them into the verdict
   table would put verdict-less rows beside verdict-bearing ones. But the filter
   is the step that made morphine reachable, so it must be auditable rather than
   merely counted. Main table shows the 259 survivors; a link shows the 107 by
   category with examples. *My call — the alternative of hiding them entirely is
   defensible and cheaper.*

5. **No invented drug-likeness band.** The `data-` vocabulary in an earlier draft
   included a "drug-likeness band", which exists nowhere in `chain.py` — QED is a
   bare float. Minting a band would be a new user-visible claim about a compound
   that the CLI never makes and the oracle cannot check. Filtering instead uses
   facts that already exist: verdict, evidence level, PAINS present, Lipinski
   violation count, `max_phase` present, and QED as a numeric attribute compared
   against a user-set threshold. No label, no claim.

6. **Slug and identity.** `slug(scientific name)` stays the filename and the URL;
   lookup is typed name → tier 1/2/3 → scientific name → slug. `query` holds the
   scientific name. For white willow that is `Salix alba`, reached via tier 3,
   with the chosen usageKey recorded per decision 1.

## What is left to the builder

- Template decomposition, CSS, and the visual design of the page. The one hard
  rule: the two columns are visually separate and never adjacent to a combined
  figure. The v1 palette is a starting point, not a requirement — cream
  background, deep green and warm amber accents, Georgia for headings, system
  sans for data.
- The exact `data-` attribute vocabulary, as long as filtering needs no
  formatting logic in JS.
- Jinja vs plain `string.Template` is settled as Jinja (it is a declared dep).
- How `run_id` is generated and how long a finished run's event log is kept.
- Which 50–100 aliases go in the table beyond the five pre-run plants.
- Whether `present.py` returns dataclasses or plain dicts.

## Known risks

1. **The `present.py` refactor touches the CLI.** The CLI is the current test
   oracle and has no tests yet. Mitigation: write the `verdict()` and
   `measured_activity()` tests *before* refactoring, so the refactor has
   something to break against. This reverses the stated "tests can come after",
   and I would do it for this one step only.
2. **Turmeric's pre-run may take tens of minutes** and could hit a COCONUT rate
   limit. Mitigation: run sequentially, keep the circuit breaker, accept an
   `INCOMPLETE` label if it comes to that rather than retrying for hours.
3. **One-run-at-a-time will feel restrictive** if two people ever use it. A
   deliberate trade; revisit only if the constraint is actually hit. Note this
   is now a scheduling choice only — run *isolation* is handled by
   `reset_run_state()`, not by the lock.
4. **The alias table is an editorial surface.** It will be wrong eventually.
   Mitigation: every applied alias is stated on the page, with the scientific
   name it resolved to, so a wrong row is visible rather than silent.
5. **The committed files roughly double** (top-10 records and their proteins).
   At five plants that is ~5 MB in git, which is fine; the discipline is that
   `.cache/` stays out. Report any plant whose file exceeds ~2 MB rather than
   trimming it silently.
6. **Schema 2 is a one-way door for the pre-runs.** Anything that forces a
   sixth schema field after the four fresh runs costs those runs again. The
   mitigation is the sequencing note above, not a technical one.
