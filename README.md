# Pharmakon

Type a plant name. The tool asks several public databases in a fixed order and
reports which of that plant's compounds look like drug candidates, which are
already drugs, and what each verdict rests on. You never pick a database or
write a query.

Clone it and run it. Opium poppy ships with its result committed, so a fresh
clone prints real output having fetched nothing.

---

## What the opium poppy run actually shows

*Papaver somniferum*, 366 compounds from COCONUT, 259 surviving the
primary-metabolite filter, every number below traceable to a database record.

### Drug-likeness and measured activity disagree, and that is the point

| | Codeine | Morphine |
|---|---|---|
| QED (shape, RDKit) | **0.80** | 0.70 |
| Best potency vs mu-opioid receptor | pChEMBL 6.98 | **pChEMBL 9.85** |
| Proteins at ≤ 1 µM | 2 | 16 |

Codeine has the *better-looking* molecule and roughly a thousandfold weaker
measured potency. Any single "drug-likeness score" would have hidden that, so
the two are reported as separate columns and never combined.

### 161 of 259 compounds have no single-protein potency value

That is the real finding about natural-product screening, and it is reported as
its own pair of verdicts — `NO POTENCY MEASURED, DRUG-LIKE` (105) and
`NO POTENCY MEASURED, NOT DRUG-LIKE` (56) — which say that no potency number
exists, not that the compound is inactive. Of the 105 drug-like rows, 58 have no
ChEMBL record or activity record of any kind; the other 47 were assayed, and each
row's own reason says how. "No single-protein potency value" and not "no potency
value on record": the last 32 rows below have activity records in ChEMBL, and
what this tool will not do is read a number measured against a cell line, a
tissue or an unspecified target as potency against a protein. Those rows may
well carry a number somewhere; this tool does not count it, and says so rather
than reporting an absence it has not established.

It is not one claim but four, and each row's own headline says which of the four
it is:

| What the row actually says | Count |
|---|---|
| not in ChEMBL at all — **nobody has looked** | 93 |
| in ChEMBL, carrying no activity record — **nobody has assayed it** | 3 |
| tested against single proteins, and **not one record reports a potency value** | 33 |
| ChEMBL holds activity records, none of them against a single protein — **this tool does not count them** | 32 |

So "never been tested against anything" is true of 96 of the 161 and false of
the other 65. The heading of this section said it of all 161 until the final
whole-branch review, which is the one claim this project exists to refuse, made
about its own headline finding. `tests/test_readme.py` now ties every number on
this page to the committed data, this split included.

| Verdict | Count |
|---|---|
| `NO POTENCY MEASURED, DRUG-LIKE` — drug-shaped, with no single-protein potency value on record — not absence of effect | **105** |
| `NO POTENCY MEASURED, NOT DRUG-LIKE` — no single-protein potency value on record — not absence of effect, but the shape is not promising | **56** |
| `MEASURED, NOT ACTIVE` — tested, and it was weak | 32 |
| `MEASURED ACTIVITY, NOT A DRUG` — worth investigating | 25 |
| `PROBABLY AN ASSAY ARTIFACT` — looks active, evidence is the misleading kind | 13 |
| `SKELETON HAS MEASURED ACTIVITY` — the isomer is unverified | 13 |
| `APPROVED DRUG` | 10 |
| `PRECURSOR TO A KNOWN DRUG` | 5 |

`MEASURED, NOT ACTIVE` was 25 and the artifact count 20 until the artifact
verdict was gated on something having reached 1 µM; seven rows that nothing
measured as active moved across. The live numbers are always
`verdict_tally` in `data/results/papaver-somniferum.json`.

### Four of the five morphine records have stereochemistry nobody can confirm

COCONUT holds five records for this plant sharing morphine's connectivity block
`BQJCRHHNABKAKU`. One is morphine. The other four carry stereo descriptors
(`-UHFFFAOYSA-N`, `-NOSXKOESSA-N`, `-WCDDQEBASA-N`) that **ChEMBL has no entry
for at all**, so which isomer those records mean genuinely is not known.

So for those, the tool does not pick a ChEMBL form and attach its numbers. It
retrieves every form sharing the block and reports the range:

```
form CHEMBL1888905      max_phase=None  top pChEMBL None
form CHEMBL2133708      max_phase=None  top pChEMBL None
form CHEMBL2139208      max_phase=None  top pChEMBL None
form CHEMBL409938       max_phase=None  top pChEMBL 9.49
form CHEMBL5665374      max_phase=None  top pChEMBL 9.49
form CHEMBL70/MORPHINE  max_phase=4.0   top pChEMBL 9.85
top pChEMBL across the class ranges 9.49 to 9.85
  -- read as a range, not as one compound's potency
```

**Connectivity-only evidence cannot reach the top tier.** It may say "this
skeleton has strong measured activity". It may not say "this compound has
strong measured activity". Attaching (−)-morphine's pChEMBL 9.85 to a record
whose stereo descriptor says otherwise would be a false claim — the morphine
connectivity class contains both the active (−) and the inactive (+) form.

### COCONUT's paging loses rows, and it nearly cost us morphine

Probed on this plant, which COCONUT reports as 366 rows:

- A full sweep at `limit=100` fetches 366 rows but only **352 distinct** ones;
  14 rows repeat a molecule already returned.
- The loss is **deterministic**. 72 repeated calls across every accepted sort
  order never moved off 352.
- `sort` accepts only `recent` and `relevance`, and page 1 holds the same 100
  molecules under all three orderings — **sorting cannot partition the query.**
- `type=filters` offers `mw:300..320` bands, but filters and the organism tag
  cannot be combined (HTTP 500). `offset` is silently ignored on a tag search.
- Smaller pages lose *more* (`limit=25` → 288 distinct): every page boundary is
  another chance to reshuffle.
- Even **one row per query** (`limit=1`, 366 separate requests) returns only
  **326 distinct**. Row *N* is not stable between requests either, so no query
  shape reliably enumerates the set.

What works is that different query shapes lose *different* rows. Sweeps at page
sizes 100, 99, 90, 80, 75, 60 reach 360; one row per query adds the last 6.
**366 of 366** — 2,562 rows fetched, 2,196 of them repeats. Anything still
missing after that is labelled `INCOMPLETE`; disclosed beats claimed.

This was not a tidiness exercise. The one-row pass is what recovered
`CNP0144618.2`, **the only COCONUT record carrying morphine's actual
stereochemistry**. Before the fix the chain saw 353 of 366 compounds, that row
was among the missing, and the most famous plant drug there is could only be
reported at skeleton level. With it, morphine is an exact match to CHEMBL70 and
earns `APPROVED DRUG` on its own evidence.

### COCONUT stores compounds under registry numbers, so name search misses drugs

COCONUT's names for the five morphine-skeleton records are `NCGC00247707-01`,
`143-70-4`, `methyl[?]diol` and two systematic names. **Not one contains the
string "morphine".** Any tool that searches COCONUT by compound name will
silently miss real drugs.

This is why an early run reported morphine as absent from opium poppy. A typed
name is now resolved to an InChIKey through PubChem and matched on structure —
the first 14 characters of the key, which are the connectivity block.

### Filtering targets changes the numbers enormously

Morphine has 1,685 activity records; only 584 are against single proteins. The
rest are 734 `ORGANISM`, 118 `UNCHECKED`, 85 `ADMET` and so on. Papaverine has
2,297 records and 404 on single proteins. Counting raw records would have
turned 2,297 pieces of mostly-irrelevant data into an apparent mountain of
evidence, so only `target_type == "SINGLE PROTEIN"` is ever counted, and
everything excluded is printed with its count.

### Papaverine is the case the artifact verdict exists for

165 proteins tested, 39 with a potency value — and its single strongest record
(pChEMBL 8.55) is a `Potency` screening readout against a *mouse* nuclear
receptor. It still earns `MEASURED ACTIVITY, NOT A DRUG`, because it also has
developed PDE10A IC50s, but the screening-readout weakness is printed as a
caveat on the row rather than quietly counted as strength.

### A dead service must never look like absence of data

ChEMBL returned HTTP 500 on every endpoint, `status.json` included, for about an
hour during development. Reporting that as "nothing measured" would have
asserted, of every compound in the run, something no data supported — false for
some of them and unearned for the rest. There is now a circuit breaker
(after four consecutive failures a database is treated as down for the rest of
the run and later calls are recorded as skipped, not retried for hours) and a
distinct state: `ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')`.

The rule has been tested against a real failure once, and the evidence is
history rather than a property of the data today. Commit `a193f6a` holds
`data/results/digitalis-purpurea.json` as captured while UniChem was returning
HTTP 500 — 9 of 146 calls failed — and nine foxglove rows shipped in it as `NO
VERDICT`, headlined "an outage, not a finding", with no claim about the compound
either way.

The re-run in `5a8d80b` found UniChem up and answered all nine, so we now know
what each of them was. **Three** of the nine do carry evidence that "nothing
measured" would have denied: `CNP0142639.7` and `CNP0213332.1` have 5 and 7
potency values and read `PROBABLY AN ASSAY ARTIFACT`, and `CNP0150344.0` reads
`SKELETON HAS MEASURED ACTIVITY`. The other **six** turned out to have nothing
to report — four have no ChEMBL record at all, one was tested with no potency
value, and one has records but none against a single protein — so for them
"nothing measured" would have been the right answer.

That is the real defence of the rule, and it is a stronger one than "the other
label would have been wrong". During an outage you do not know which six you
are looking at. A claim you cannot support is wrong even when it later turns out
true: six of these rows would have been correct by luck, asserted on evidence
nobody had, and three would have been outright false negatives. `NO VERDICT` is
the only one of the nine answers that was actually earned at the time.

Those rows also named the wrong database — they said ChEMBL, which had answered
every call it was given — which is the defect `650e3a6` fixed. No committed row
demonstrates the outage path any more; it is pinned by tests instead, which is
the right place for it, since whether a public database is up is not ours to
fix.

---

## Run it

Two commands. You need Python 3.13+, [uv](https://docs.astral.sh/uv/) and git.

```bash
uv sync                             # installs the locked dependencies into .venv
uv run python server/chain.py       # opium poppy, from the committed result
```

That prints the whole chain with **zero API calls**, in about a second. To see
morphine's record and where it landed:

```bash
uv run python server/chain.py --show morphine,codeine,papaverine
```

### Running a plant that does not ship with a result

```bash
uv run python server/chain.py "Chelidonium majus"
```

**The first run for a new plant is slow** — several hundred HTTP calls to five
public APIs, which for a 366-compound plant takes a few minutes. Every response
is cached under `.cache/`, keyed by the sha256 of the request, so **every later
run of that plant is instant**. When it finishes it writes
`data/results/<plant>.json`; commit that file and the plant ships ready for
everyone else. `--refresh` re-fetches a plant that already has a result.

`uv run python server/chain.py --list` shows which plants ship ready.

### What is committed and what is not

- **Committed:** `data/results/*.json`, about 600 KB per plant. Conclusions and
  the identifiers behind them. No raw API responses.
- **Never committed:** `.cache/`. That is the raw HTTP bodies, and it is how
  repositories get enormous. It is in `.gitignore` and must stay there.

There is no deployment target: the deliverable is clone-and-run. There is a
local server, added after this paragraph first said there was not. It reads the
committed JSON and makes no API calls:

```
uv run uvicorn server.app:app --reload     # then open http://127.0.0.1:8000
```

The page shows the same verdicts, headlines and caveats the terminal does, from
the same strings in `server/present.py` — one copy layer, so the two readers
cannot drift apart. Every row links to a page for that compound. Opening either
fetches nothing.

It opens with a search box, which resolves a typed name against the plants that
already have a committed result file here — the scientific name, the genus, the
species epithet or the slug — and nothing further. That limit is stated beside
the box, because the curated alias table and the GBIF tiers that would answer a
common name are not built yet: a typed name matching nothing says what this
checkout holds and is not evidence about the plant. Submitting the box makes no
API call either.

---

## The chain

Plain code. One fixed call shape per step, each step feeding the next. No
identifier is ever constructed here; every identifier printed was returned by
the database named beside it.

| # | Database | The question it answers |
|---|----------|------------------------|
| 1 | GBIF | Is this an accepted plant name? |
| 2 | COCONUT | Which compounds are reported in it? |
| 3 | ChEMBL | What has each compound been tested against? |
| 4 | UniProt | What are those proteins, exactly? |
| 5 | Reactome | Which pathway are they in? *(not written yet)* |
| 6 | ClinicalTrials.gov | Has it been given to people? *(not written yet)* |

Supporting calls: PubChem turns a typed compound name into an InChIKey, and
UniChem answers the connectivity question (ChEMBL's own `__startswith` filter
on InChIKey is an unindexed scan taking one to two minutes per call; UniChem
answers in about 1.3 seconds and reports explicitly that stereochemistry was
not matched).

No AI anywhere in the chain. A language model may sit only at the two ends:
turning a typed question into a starting point, and writing a closing summary
strictly from data the code retrieved.

For opium poppy the run is 439 single-protein UniProt accessions asked about and
439 returned — 415 reviewed, 419 with a function annotation, 357 with Reactome
cross-references, 310 human and 45 rat. Nothing yet separates human from
non-human measurements, and the output says so: a rat PDE10A result is not a
human result.

## Honesty rules

These are the reason the tool exists, not a disclaimer bolted on.

- **Nothing here says a compound will work as a drug.** The strongest thing any
  verdict says is "already investigated" or "worth investigating".
- **"No data" is a distinct verdict from "no activity."**
- **Volume measures attention, not efficacy.** 2,297 activity records means more
  study, not more effect.
- **Likely artifacts are flagged, not counted as positives.** A PAINS
  substructure, potency only from screening readouts, or potency against 20+
  unrelated proteins earns `PROBABLY AN ASSAY ARTIFACT` — but only where
  something reached 1 µM in the first place. The verdict explains away an
  apparent positive; where there is none, the signal is printed as a caveat and
  the row keeps the claim it earned, `MEASURED, NOT ACTIVE`.
- **Only single-protein targets are counted,** and everything excluded is shown.
- **Every step names the database that answered it,** with a link to the record.
- **Connectivity-only evidence cannot reach the top tier.**
- **A compound whose skeleton family already contains an approved drug is marked
  "NOT a new lead",** even when its own evidence is strong. The tool exists to
  find compounds that are not drugs yet.

## The verdicts

| Verdict | Requires |
|---------|----------|
| `APPROVED DRUG` | exact InChIKey match, ChEMBL `max_phase` 4 |
| `MEASURED ACTIVITY, NOT A DRUG` | exact match, potency ≤ 1 µM on a single protein |
| `SKELETON HAS MEASURED ACTIVITY` | connectivity-class match only — isomer unverified |
| `PROBABLY AN ASSAY ARTIFACT` | 1 µM reached, **and** PAINS, screening-only, or 20+ potent |
| `MEASURED, NOT ACTIVE` | potency values exist, none reaches 1 µM |
| `PRECURSOR TO A KNOWN DRUG` | nothing quantified on it, skeleton family has a `max_phase` 4 entry |
| `NO POTENCY MEASURED, DRUG-LIKE` | no ChEMBL record, or no single-protein potency value; no Lipinski violation, no PAINS match, QED 0.5 or above |
| `NO POTENCY MEASURED, NOT DRUG-LIKE` | the same absence of a potency number, and at least one of those three drug-likeness tests fails |

`NO VERDICT` is separate: the chain could not get an answer from ChEMBL. An
outage, not a finding.

In the table a `max_phase` of `4*` means some form in the connectivity class is
an approved drug — **not** that this compound is one. The `evidence` column
reads `compound` or `skeleton`.

## Repository layout

```
server/chain.py              the chain and the terminal reader, steps 1-4
server/present.py            every word either reader shows; the only copy layer
server/app.py                the local server: reads committed JSON, no API calls
server/templates/            place present.py's strings; decide nothing
server/static/               app.css (layout only) and app.js (shows and hides)
tests/                       the suite, including the guards on the four above
data/results/*.json          committed results, one per plant: clone and run
.cache/                      raw API responses, gitignored, never committed
scripts/                     fixture recovery from a dead Neo4j pipeline
data/recovered/              17 tables scraped from an old notebook's output
data/normalised/             those tables as plants / compounds / links / uses
plantgraph/                  a previous repository, for reference, never committed
```

`data/recovered` and `data/normalised` are **test fixtures only**, from a Neo4j
pipeline whose 60 GB of source data was deleted; only rendered notebook output
survived. The four tables are deliberately kept separate — a plant with 5
compounds and 5 uses is 5 + 5 rows, not 25, and flattening them would make every
count lie. `manifest.json` records what pandas elided or truncated. 98 of the
133 compound names are truncated and have no structure: disclosed data loss, not
a bug to fix.

## Not built yet

Steps 5 (Reactome) and 6 (ClinicalTrials.gov) — the UniProt step already
collects 357 Reactome cross-references, so step 5's input is in hand. Compound
as a starting point. Any UI.
