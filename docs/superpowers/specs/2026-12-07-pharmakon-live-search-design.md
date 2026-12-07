# Pharmakon: live search design

**Date:** 2026-12-07
**Status:** approved in conversation; builder check done and its findings applied
**Extends:** `docs/superpowers/specs/2026-12-05-pharmakon-ui-design.md` (the page
design for committed results). That document stands except where this one
supersedes it: the verdict set, the result-page layout, the palette, and the
route table.

---

## 1. Intent, and why

Pharmakon answers one question: *for this plant, which of its compounds look
like drug candidates, which are already drugs, and what does each verdict rest
on?* Phases 1 and 2 built the chain and a page that renders two plants shipped
on disk. What does not exist is the thing the project was for: typing a name
you choose and getting an answer.

Today the tool can only answer about *Papaver somniferum* and *Digitalis
purpurea*, and only if you type them in Latin. That is a slideshow, not a tool.
This design closes the gap.

The second reason is a finding, not a feature. Poppy has 161 compounds with no
usable potency number. **105** of them have zero Lipinski violations, no PAINS
match and QED >= 0.5. That is the largest interesting group in the whole result:
drug-shaped, and nobody has a potency number for them. The current page folds
it at the bottom as noise. Foxglove is the control: only **12** of its 126 clear
the same bar.

"No potency number" is **not** "never tested". Of poppy's 105, only 58 were
never tested; the rest were tested and produced no usable number (section 7.3).
An earlier draft of this document said "never tested" of all 105. That was
false, and it is exactly the confusion this project forbids.

## 2. Goals

1. Type a plant name in any common form and get a live answer.
2. Type a compound name and get an answer in seconds: from disk if it is
   already known, otherwise live from ChEMBL.
3. A plant run starts a job you can walk away from; you are told when it is
   done; closing the tab does not kill it.
4. **While a plant runs, the page shows each database answering in turn —
   GBIF, then COCONUT, then ChEMBL, then UniProt. Not a spinner: the sequence
   is the explanation of where the evidence came from.** (Restored from the
   2026-12-05 spec; an earlier draft of this document dropped it silently.)
5. Every number on the page links to the record it came from, at the database
   it came from.
6. Drug-like compounds with no potency number anywhere are ranked and shown
   first, each row saying *why* there is no number.
7. A result the user wants kept is kept, by the user's choice; everything else
   is thrown away.
8. A killed or interrupted run is recoverable without redoing the network work.
9. A running plant job can be cancelled from the page.

## 3. Non-goals

- Multi-user, hosted, or authenticated. One person, one machine.
- More than one *plant* run at a time (see Constraints).
- A task queue, a message broker, or a database server.
- Chain steps 5 (Reactome) and 6 (ClinicalTrials.gov). Postponed, not
  cancelled; they change the result schema and are out of scope here.
- Any model inside the chain. See Constraints.

## 4. Anti-goals

Things that would make this a failure even if every feature worked:

- **A page that implies a compound will work as a drug.** The vocabulary is
  "worth investigating" and "already investigated". Nothing stronger, anywhere.
- **A single blended score.** Drug-likeness is a shape calculation. Measured
  activity is an experiment. They stay in separate columns and are never added.
- **An outage that reads as absence of data.** "No data", "no activity" and "we
  could not ask" are three different claims and must render as three different
  claims.
- **"Tested, no number" presented as "never tested".** Section 7.3.
- **Skeleton evidence presented as compound evidence.** Connectivity-block
  matches say "this skeleton has", never "this compound has".
- **A caveat behind a click.** Caveats render beside the verdict they qualify.
- **A count that looks complete when it is filtered.** The page discloses its
  own filtering.
- **A repository that grows every time someone searches.** Raw API bodies are
  never committed. User-kept results live outside the committed data set.

## 5. Constraints

| Constraint | Source |
|---|---|
| No model anywhere in the chain; code never invents an identifier. A model may sit only at the two ends. | project rule, from the outset |
| One plant run at a time, enforced by a lock | avoids rate-limiting and bans from COCONUT / ChEMBL |
| No new runtime dependency: no Postgres, no Procrastinate, no Celery, no Redis | decided in conversation 2026-12-07 |
| `.cache/` is never committed; only the small per-plant artifact is | user instruction, explicit |
| `plantgraph/` is read-only reference and is never committed | user instruction, explicit |
| `present.py` is the only place anything is formatted; routes format nothing | 2026-12-05 spec |
| Only the run routes touch the network (`POST /run`, `GET /compound` on a miss). `POST /search` classifies offline. | extends the existing rule |
| Python 3.13, uv, FastAPI, Jinja2 with StrictUndefined, RDKit | existing stack |
| Separate branch, separate PR, separate commit per task | user instruction |

## 6. Approaches

Three orders were considered. The *how* was largely fixed by what exists — the
chain, `present.py`, the schema — so the real choice was sequencing.

**A — finish the cached demo first.** Alias table, pre-run turmeric, aloe and
white willow, apply the new layout; no live runs.
*Trades:* five plants, instant, nothing can fail in a demo. But it is still a
slideshow, and it delays the only part that was ever the point.

**B — build the job machinery first.** `POST /run`, worker, job record, running
page, runs list; style afterwards.
*Trades:* a real tool soonest, but every iteration costs a 45-minute run, and
the hardest piece gets debugged first with nothing else working around it.

**C — compound runs first, plant runs after. CHOSEN.**
A compound entered on its own goes straight to ChEMBL: no GBIF, no COCONUT.
**Seconds, not 45 minutes.** So the compound path needs no job record and no
notification, and it still exercises the whole live pipe — ChEMBL, UniProt,
`present.py`, the new layout, keep-or-discard — in a form that can be iterated
on in seconds. Plant runs are then the same code with a job wrapper around it.

*Chosen because* it puts working, live software in front of the user before the
hardest piece is started, and that piece is then built on parts already proven.

## 7. The design

### 7.1 Two entry paths

One box. What the user typed decides which path runs.

| Typed | Path | Time |
|---|---|---|
| a plant name | GBIF -> COCONUT -> ChEMBL -> UniProt | ~45 min, as a job |
| a compound already in a committed or kept result | read from disk | instant |
| any other compound name | ChEMBL -> UniProt, live | seconds |

The on-disk rule is the one plants already follow: a plant that ships committed
is shown from its file, not re-run. A compound gets the same treatment. Typing
"morphine" shows poppy's morphine row, with its plant, its organism count and
its full verdict. Only a compound found nowhere on disk goes live.

**A lone compound (the live path) gets:** every verdict except one, using chain
steps 3 and 4 unchanged. The "NOT a new lead" mark survives, because
`_family_drug()` falls back to the compound's own ChEMBL connectivity class.

**A lone compound cannot get, and the page says so in words:**

- `PRECURSOR TO A KNOWN DRUG` — its only test is membership of `drug_skeletons`,
  which is built from the plant's sibling compounds (`chain.py:919`). No plant,
  no siblings.
- which plants contain it, and COCONUT's organism count;
- the structure filter's organism-count test, which needs that count.

**Identity:** a lone compound has no COCONUT identifier, so it is identified by
its InChIKey. That key names its page, its kept file and its outbound links.
No COCONUT call is added to the live compound path.

### 7.2 Resolving what was typed

**`POST /search` classifies offline**, then hands off. In order:

1. a committed or kept plant, by name or alias -> its page;
2. a committed or kept compound, by name, IUPAC name or InChIKey -> its row;
3. the plant alias table (a static file: "turmeric" -> *Curcuma longa*) -> a
   plant run;
4. anything else -> the live compound path.

If the live compound lookup finds nothing, the page says so and offers to run
the name as a plant instead. The rule errs toward the path that costs seconds,
not the one that costs 45 minutes.

**Plants** — tiers 2 and 3 (GBIF) run inside the plant run, not inside
`POST /search`. The alias table needs no network and is not blocked by them.

**Compounds** — PubChem name lookup to obtain a structure, then ChEMBL by
InChIKey. The page states which identifier it resolved to and where that came
from, because code never invents an identifier.

**Ambiguity** — when a name matches several records, the user picks from a list.
The tool does not choose silently.

### 7.3 The verdict set changes

`NOTHING MEASURED` splits in two. Decided by the user 2026-12-07 (option a):

| Verdict | Test | poppy | foxglove |
|---|---|---|---|
| `NO POTENCY MEASURED, DRUG-LIKE` | today's `NOTHING MEASURED`, and 0 Lipinski violations, no PAINS match, QED >= 0.5 | 105 | 12 |
| `NO POTENCY MEASURED, NOT DRUG-LIKE` | today's `NOTHING MEASURED`, and fails any of the above | 56 | 114 |

**Every row in both says which of four things is true of it.** These come from
the existing `activity.state` field; nothing new is computed:

| `activity.state` | Row says | poppy drug-like | foxglove drug-like |
|---|---|---|---|
| `no ChEMBL record` | not in ChEMBL — never tested there | 55 | 8 |
| `in ChEMBL, nothing measured` | in ChEMBL, never tested | 3 | 0 |
| `measured` | tested, no potency number recorded | 29 | 1 |
| `records exist, none on a single protein` | tested, but never against a single named protein | 18 | 3 |

The section heading never says "never tested". It says "no potency measured",
which is true of every row in it.

Thresholds are **the author's call**: they are the values already stored in
`drug_likeness`, so the split adds no new calculation.

A PAINS match in this group sends a compound to `NOT DRUG-LIKE`. It does **not**
get the artifact verdict — that label only applies where something looked
active, and nothing here did.

This is a verdict change, not a display change: it moves `verdict_tally`, the
committed result files, and a substantial share of the test suite.

### 7.4 The result page

Sections, ordered by how much attention the verdict deserves. Layout approved by
the user 2026-12-07; the outage section and the corrected labels were added
after the builder check.

```
Papaver somniferum
366 compounds · 259 past the structure filter · retrieved 4 Dec 2026 · 107 dropped, and why

[All 259] [Could not ask 0] [No potency, drug-like 105] [Approved drug 10]
[Active, not a drug 25] [Precursor 5] [Probable artifact 13] [Skeleton only 13]
[Measured, not active 32] [No potency, not drug-like 56]

■ COULD NOT ASK — A DATABASE DID NOT ANSWER                              0
  (shown only when non-zero; names the database that failed)

┃ 105 compounds here are drug-shaped and have no potency number anywhere.
┃ 58 of them have never been tested at all. That is a statement about what
┃ nobody has measured — not about effect.

■ NO POTENCY MEASURED · DRUG-LIKE                                      105
  Compound                  QED   logP   MW   Why no number       Verify at source
  (S)-N-Methylcoclaurine   0.91    2.6  313   never tested        COCONUT · PubChem
  ...ranked by QED, ties by InChIKey

■ ALREADY AN APPROVED DRUG                                             10
■ MEASURED AND ACTIVE, NOT A DRUG                                      25
■ PRECURSOR TO A KNOWN DRUG                                             5
■ PROBABLY AN ASSAY ARTIFACT                                           13
■ SKELETON HAS MEASURED ACTIVITY                                       13
▸ Measured, and not active                                             32
▸ No potency measured, and not drug-like                               56

Where every one of these came from
  name        GBIF — EXACT, ACCEPTED, confidence 99, Papaveraceae   gbif.org/species/2888439
  compounds   COCONUT — 366 for this organism, 107 dropped          what was dropped
  activity    ChEMBL — exact InChIKey where one exists, UniChem connectivity otherwise
  proteins    UniProt — 133 entries, reviewed status per protein
  calls       770 calls, 0 live — every answer from stored responses
```

Fixed properties of this layout:

- **Outages first**, when there are any: "we could not ask" outranks every
  finding, because every finding below it is incomplete.
- Then the no-potency drug-like group. Approved drugs come after it, framed as
  the calibration check — morphine ought to be there — not as a finding.
- Every section shows its count, including the folded ones. Nothing is hidden;
  two groups are folded. The outage section is never folded.
- Caveats sit on the row. The "NOT a new lead" mark appears inside the
  no-potency section too.
- Chips filter; they do not reorder.

### 7.5 Colour

Validated with the data-viz palette validator, not chosen by eye, with the
outage colour included. Both modes pass every gate: worst adjacent colourblind
separation 11.8 light / 11.1 dark against a target of 8; worst normal-vision
separation 20.5 / 19.4 against a floor of 15.

**All text wears text ink.** Identity is carried by a swatch, a filled pill and
a 2px rule under the section heading — never by coloured text.

| Section (page order) | Light | Dark |
|---|---|---|
| could not ask (outage) | `#ec4647` | `#eb6263` |
| no potency measured, drug-like | `#6a4ce2` | `#9887ef` |
| approved drug | `#008a17` | `#0aac23` |
| active, not a drug | `#257de0` | `#338ced` |
| precursor | `#00b894` | `#00a888` |
| probable artifact | `#f2a600` | `#d28e05` |
| skeleton only | `#ee7fac` | `#e24d8b` |
| the two folded groups | `#8a8a8a` | `#9c9c9c` |

The outage colour is never grey. Grey means "folded, nothing to report"; an
outage means "we do not know", and anti-goal 3 requires the two to look
different.

Section order is the colourblind-safety mechanism and is not cosmetic: the first
ordering tried put pink next to teal, 4.4 apart for deuteranomaly. Reordering
sections requires re-running the validator.

Ink: `#191919` on `#ffffff`, `#efefef` on `#191919`. The artifact pill is the
only one with dark text on its fill. Dark mode is a separate validated set.

### 7.6 Outbound links

Every identifier in a result file is real, so every one links. Already stored:

| Click | Goes to |
|---|---|
| the plant name | `gbif.org/species/{usage_key}` — stored as a URL already |
| a compound | its COCONUT record, by `identifier` |
| any structure | PubChem, by InChIKey |
| a measured number | the ChEMBL molecule, by `form` |
| a target | the ChEMBL target, by `target_chembl_id` |
| a protein | UniProt, by `accession` |

**Not yet stored:** the individual assay and the paper behind a number.
`ACTIVITY_FIELDS` (`chain.py:316`) already requests `assay_chembl_id` and
`document_chembl_id`; the chain discards them. Because the stored responses
already contain them, keeping them costs no new API calls. This happens in
plan 1.

### 7.7 Running a plant

A thread, a lock, and a JSON file per job. No queue, no broker, no database
server.

Job status moves one way only:

```
queued -> collecting -> awaiting confirmation -> running -> done
                                                         -> failed
                                                         -> interrupted
          (cancelled is reachable from every state before done)
```

- `collecting` is steps 1 and 2. Only then is the compound count known.
- `awaiting confirmation` is **the cost gate**: the page shows how many
  compounds were found and roughly how many calls the rest will take, and asks.
  The user confirms or cancels. A `--yes` flag on the command line skips the
  gate for unattended runs. (Asked for at the original design approval; it does
  not exist today.)
- `interrupted` means the server stopped under the run. `failed` means a
  database refused. They are different claims and the page says which.
- `cancelled` is the user's own choice, from a button on the job page.

**Progress stream:** each call the chain makes is reported to the job page as it
happens, so the page shows GBIF answering, then COCONUT, then ChEMBL, then
UniProt (goal 4). Today `_progress()` writes to the terminal only; it gains a
per-run sink.

**Per-run state.** Today the call log (`CALLS`, `chain.py:60`) and the failure
breaker (`_consecutive_failures`, `chain.py:64`) are module-level and never
reset. Inside a long-lived server that means a database that failed four times
is skipped for the life of the process, and every run's result file carries
every earlier run's calls. Both move into per-run state, created fresh for each
run. This lands in **plan 3**, because plan 3 is the first to run the chain
inside the server.

With per-run state, a compound lookup does not have to wait behind a 45-minute
plant run. Plant runs still take the lock, one at a time. A shared limit on
outbound calls per database keeps the total polite.

### 7.8 Running the same thing twice

**Pressing the button twice does not run it twice.**

- **Same plant already running** -> the second request goes to the job already
  in flight. Matched on (plant, schema version); a schema-2 result does not
  satisfy a request that needs schema 3.
- **Every API answer is stored in a file named after the question**
  (`sha256(url + body)`). Both committed plants show `live: 0` across 770 and
  317 calls — every one served from disk.
- **Failures are never stored.** A re-run re-asks exactly what failed.
- **Recovery is just running it again.** There is no saved position and none is
  needed: the path is fixed, so re-walking it replays stored answers at disk
  speed until it reaches the first unanswered question, then goes live from
  there. A run killed at minute 40 of 45 finishes in minutes. **This depends on
  per-run state (7.7):** with today's module-level breaker, a database that
  tripped in an earlier run would be skipped on the re-run, and the run would
  never go live again.
- **Result files are written to a temp file in the same directory and swapped
  into place**, so a crash leaves the previous file intact.
- **Every sort needs a total order,** with the InChIKey as final tiebreaker, or
  row order drifts between runs of identical data.

**The honest limit:** this is reproducible within a stored set of answers, not
across time. The same plant in six months can legitimately differ. So every
result records its date and its live/stored call counts, there is a way to run
ignoring stored answers, and the file records which kind of run produced it.

**Author's call:** an interrupted run is not restarted automatically. A run
failing for a real reason should not retry itself forever.

### 7.9 Keeping a result

The user chooses. Decided in conversation: *"A user can store it and delete it.
It should be user choice."*

**Author's calls:**

- Every live result is written to a temporary, git-ignored folder as soon as it
  finishes, so the page can render it and `POST /keep` has something to keep.
- `POST /keep` moves it to the kept folder (also git-ignored). `POST /discard`
  deletes it. Unkept temporary results older than a day are swept on startup.
- Kept results are keyed by plant name or InChIKey, plus schema version. Keeping
  twice overwrites; it does not duplicate.
- **A kept result never shadows a shipped one.** `/plant/{slug}` always serves
  the committed file; a kept run of the same plant is reached at `/kept/{key}`,
  labelled with its own date and call counts. Two runs of the same plant are
  different evidence and stay visibly separate.
- `data/results/` stays what it is: the small committed artifacts that ship with
  the tool.

### 7.10 The two ends

The project rule from the outset: no model in the chain; a model may sit only at
the two ends. Neither end was ever built, and no plan ever created a task for
it.

- **Input end:** reads what was typed and decides plant or compound.
- **Output end:** summarises what came back.

**Author's call:** both ends are built as stubs. The input stub is the offline
rule in 7.2; the output stub renders nothing. The chain stays provably
model-free, each end can be switched on separately, and the raw output can be
judged before anything paraphrases it. The user was invited to overrule this.

### 7.11 Route table

Supersedes the 2026-12-05 route table. The route-table test reads the block
under the `### Routes` heading below; plan 1 repoints it from the 2026-12-05
spec to this one (`tests/test_app.py:1059`), otherwise the test keeps checking
the old table and a missing route here would pass unnoticed.

### Routes

```
GET  /                          search box; the plants that ship ready
POST /search                    a typed name, classified offline -> one of the paths below
GET  /plant/{slug}              a committed result (no network)
GET  /plant/{slug}/{cid}        one compound's evidence
GET  /disambiguate?q=           candidate list when a name matches several
GET  /compound?q=               a compound: from disk if known, else live via ChEMBL
POST /run                       start a plant run; returns a job id
GET  /run/{job_id}              the job page: its status and the database sequence
GET  /events/{job_id}           live progress stream for the job page
POST /run/{job_id}/confirm      pass the cost gate
POST /run/{job_id}/cancel       cancel a job
GET  /runs                      every job, newest first
POST /keep                      keep a live result
POST /discard                   delete a kept or temporary result
GET  /kept/{key}                a kept result, plant or compound (no network)
GET  /static/*                  one CSS file, one JS file, no CDN
```

## 8. Build order

Six plans, six branches, six PRs. **One prerequisite:** the 75 commits on
`chain-steps-1-4` must land on `main` first. PR #1 is merged but only covers up
to `b3815f9`; everything after it is unmerged.

| # | Branch | Contents | Why here |
|---|---|---|---|
| 1 | `schema-3` | verdict split with per-row reason; `assay_chembl_id` + `document_chembl_id`; **record a failed `step3_targets` batch in the file**; repoint the route-table test to this spec; re-run poppy and foxglove once | every later plan reads these files; all schema changes together so the plants are re-run once |
| 2 | `result-page` | the layout above including the outage section, the palette, dark mode, outbound links, provenance block | needs plan 1's fields |
| 3 | `compound-live` | per-run state (call log, breaker, progress sink); PubChem resolution; steps 3+4 for one compound; on-disk-first lookup; compound page; keep/discard; both ends stubbed | first live thing, and the first to run the chain inside the server |
| 4 | `plant-names` | alias table, tiers 2-3, white willow unblocked | independent of 2 and 3 |
| 5 | `plant-jobs` | `POST /run`, worker + lock, job record and its states, cost gate + `--yes`, cancel, progress stream, job page, runs list | needs per-run state from plan 3 |
| 6 | `plants-packaging` | turmeric, aloe, white willow pre-runs; `pyproject.toml`, `uv.lock`, CI | needs 1, 4 and 5 |

Plans 2 and 3 both rewrite `present.py` and must not run in parallel. Plan 4 is
the only one that can safely run alongside another.

**Why the failed-batch fix is in plan 1:** today a failed `step3_targets` batch
goes unrecorded, so a half-failed run cannot be told from a good one, and the
protein tally reads complete when it is not. Recording it is a new field in the
result file. Every schema change goes in plan 1, so that poppy and foxglove are
re-run once rather than twice.

## 9. Estimate

Calibration: phases 1 and 2 were ~20 tasks through the implement-then-review
loop in about 12 hours, so 30-40 minutes per task including review and fixes.

| Piece | Work | Waiting on APIs |
|---|---|---|
| 1 `schema-3` | 4-5 h | ~1.5 h |
| 2 `result-page` | 3-4 h | - |
| 3 `compound-live` (includes per-run state) | 6-9 h | - |
| 4 `plant-names` | 2 h | - |
| 5 `plant-jobs` (includes stream, gate, cancel) | 7-10 h | - |
| 6 `plants-packaging` | 1 h | 3-4 h |
| six review cycles rather than one | 2-3 h | - |
| **Total** | **25-34 h** | **~5 h** |

**30-39 hours in all.** Earlier figures in conversation (21-27, then 24-31) were
wrong: the first draft's own table summed to more than its stated total, and
the builder check added per-run state, the progress stream, the cost gate's
state and the cancel route.

**First point where the user has something worth showing: after plan 3, about
15-20 hours in** — type "morphine" and get its row from disk instantly, or type
an unknown compound and get a live answer in seconds, in the approved layout,
every number linking to its source.

**Most likely line to grow:** the verdict split in plan 1. It moves
`verdict_tally`, the committed snapshots and a large share of 512 tests.

## 10. Left to the builder

- Module layout inside `server/`, beyond the rule that `present.py` is the only
  formatting layer and routes format nothing.
- The job record's fields other than its status values (7.7).
- CSS organisation and the template split, given 7.4 and 7.5 are fixed.
- Which PubChem endpoint resolves a compound name, and its failure copy.
- The alias table's contents beyond the five plants named in the 2026-12-05
  spec.
- The stream's transport (server-sent events was the 2026-12-05 choice), given
  that closing the tab must not kill the run and reopening the page must show
  it.
- The per-database politeness limit's value.
- Test organisation, within the project's existing standard: an assertion is not
  accepted until a mutation has been shown to apply, to compile, to leave the
  suite collecting, and to produce the value it is believed to produce.
