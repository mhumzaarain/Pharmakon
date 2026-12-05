# Pharmakon UI — Phases 1–2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Get opium poppy on a local web page — schema 2 committed, all formatting in one shared layer, verdicts first with evidence on click — then prove the schema on one short fresh plant.

**Architecture:** A new `server/present.py` owns every user-visible string; `chain.py`'s CLI `render()` and the Jinja templates both consume its view models, so the CLI output is the test oracle for the page. FastAPI serves server-rendered HTML; rows carry `data-` attributes so filtering toggles visibility in the browser with no formatting logic in JavaScript. Result schema 2 stores the aggregates each verdict was computed from, so the page can justify its own verdict from committed data alone.

**Tech Stack:** Python 3.11+ (3.13 local), RDKit, FastAPI, uvicorn, Jinja2, pytest, ruff, uv.

**Spec:** `docs/superpowers/specs/2026-12-05-pharmakon-ui-design.md`

**Branch:** `chain-steps-1-4`

**Scope of this plan:** the spec's Build order phases 1 and 2. Phase 3 (turmeric and aloe pre-runs, name-resolution tiers 2–3 and the alias table, the 107-compound filtered view, compound search, full packaging migration and CI) and the live-run streaming path of goal 3 are a separate plan. Streaming is listed in neither phase of the spec's build order; it is deferred, not dropped.

## Global Constraints

- Python `>=3.11`. Line length 100 (matches existing `chain.py`).
- No CDN at runtime. Every asset is served from `server/static/`. Assume any CDN may be blocked.
- No broker, no database server, no deployment target. Clone-and-run.
- `.cache/` is never committed. Only `data/results/*.json` is.
- Drug-likeness and measured activity are **never merged into one number**, in any output.
- `ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')` must stay visibly distinct from `NOTHING MEASURED` everywhere.
- A `max_phase` shown at `evidence_level == "skeleton"` is marked `4*` and never presented as this compound's own phase.
- No user-visible classification of a compound that `chain.py` does not already compute. Specifically: no drug-likeness "band".
- All tests run with no network access.
- Verdict names, exactly: `APPROVED DRUG`, `MEASURED ACTIVITY, NOT A DRUG`, `SKELETON HAS MEASURED ACTIVITY`, `PROBABLY AN ASSAY ARTIFACT`, `MEASURED, NOT ACTIVE`, `PRECURSOR TO A KNOWN DRUG`, `NOTHING MEASURED`, `NO VERDICT`.
- **`caveats` render beside the verdict and headline, never only behind a click.** Added during execution. A caveat is not evidence — it is a qualifier *on the verdict*, and the two that matter most invert how a row should be read: "NOT a new lead" on a compound whose own evidence is strong, and the distinction between a compound nobody tested and one tested without a reported number. "Evidence underneath, on click" applies to records and proteins, not to caveats. A headline shown without its caveats is the overstatement this project exists to avoid.
- `POTENT = 6.0` (pChEMBL 6 == 1 µM). `PROMISCUOUS_PROTEINS = 20`. `UBIQUITOUS_ORGANISM_COUNT = 100`.

## Review Focus

Five conditions the spec implies that no task's happy path exercises. Each has a test pinned to the task that owns the code.

1. **A schema-1 result file read by the schema-2 renderer.** Poppy's committed file is schema 1 *today*. Reading it after the aggregates land must fail loudly, never render a page with missing numbers silently blank. → Task 5.
2. **An unknown plant slug.** `/plant/does-not-exist` must return 404 with the list of plants that do ship, not a traceback. → Task 9.
3. **`ChEMBL DID NOT ANSWER` on the page.** An outage must not look like absence of data in HTML any more than it does in the terminal. → Task 7.
4. **`None` fields reaching a template.** `pref_name`, `organism`, `first_approval` and `name` are all nullable in real data; a template that renders the string `"None"` is a lie with a confident face. → Task 7.
5. **Two separate encoding risks, both real after Task 6.** Corrected twice during execution, and the second correction reverses part of the first.
   - **Stereo-descriptor markup.** COCONUT encodes stereochemistry as ASCII markup — `(7~{S},12~{b}~{S})-9-methoxy-3-methyl-...` — in 6 of 366 names, several over 90 characters. The page must carry it through unmangled rather than truncating it mid-descriptor the way the 24-character terminal column does.
   - **Non-ASCII from our own copy.** The *input* data is pure ASCII, which is why the original mojibake assertion was dropped. But Task 5's headlines use an em dash (`DASH = "—"`, kept as an escape so the source stays ASCII), so from Task 6 onward the committed result file and the snapshot **do** contain U+2014. An em dash is precisely what mojibakes. So the UTF-8 declaration and a mojibake assertion are both load-bearing again — not because of the databases, but because of us. → Task 9.

---

## File Structure

| File | Responsibility |
|---|---|
| `tests/conftest.py` | fixtures: the committed poppy result, synthetic `targets` dicts, a `chembl` block builder |
| `tests/test_verdict.py` | every branch of `verdict()` |
| `tests/test_measured_activity.py` | `measured_activity()` and `_form_stats()` aggregation |
| `tests/test_aggregates.py` | the schema-2 aggregate block |
| `tests/test_present.py` | view models, `headline`, the two-column and `4*` rules |
| `tests/test_render_snapshot.py` | golden snapshot of the CLI render |
| `tests/snapshots/papaver-somniferum.render.txt` | the snapshot itself |
| `tests/test_app.py` | routes, 404, charset, filtering attributes |
| `server/chain.py` | **modify**: aggregates, top-10, `headline`, `SCHEMA` bump, `--yes` |
| `server/present.py` | **new**: all user-visible string formatting, once |
| `server/app.py` | **new**: FastAPI app and routes |
| `server/templates/{base,index,plant,compound}.html` | **new**: Jinja, display only |
| `server/static/{app.css,app.js}` | **new**: no CDN; JS shows and hides only |
| `pyproject.toml`, `uv.lock` | **new**: deps; `requirements.txt` stays until phase 3 |

---

## Task 1: Pin `verdict()` with tests

The `present.py` refactor in Task 7 moves formatting out of a 1,074-line file whose only oracle is its own output. These tests exist to break when that goes wrong.

**Files:**
- Create: `tests/conftest.py`, `tests/test_verdict.py`
- Test: `tests/test_verdict.py`

**Interfaces:**
- Consumes: `server.chain.verdict(c: dict, drug_skeletons: dict[str, str]) -> dict`, returning `{"verdict": str, "because": list[str], "caveats": list[str]}`.
- Produces: `compound(**overrides) -> dict` and `activity(**overrides) -> dict` fixtures in `conftest.py`, used by Tasks 2, 4 and 7.

- [ ] **Step 1: Write the failing tests**

```python
# tests/conftest.py — builders, so a test states only what it varies
import json, pathlib, pytest
ROOT = pathlib.Path(__file__).resolve().parent.parent

@pytest.fixture(scope="session")
def poppy():
    return json.loads((ROOT / "data/results/papaver-somniferum.json").read_text("utf-8"))

@pytest.fixture
def activity():
    def make(**over):
        base = {"state": "measured", "evidence_level": "compound", "records_all": 10,
                "records_single_protein": 10, "proteins_tested": 3,
                "proteins_with_potency": 2, "proteins_at_1uM_or_better": 1,
                "screening_only": False, "top_is_screening": False, "max_phase": None,
                "best": [{"pchembl": 8.0, "type": "Ki", "target": "Mu-opioid",
                          "organism": "Homo sapiens", "target_chembl_id": "CHEMBL233",
                          "uniprot": ["P35372"], "form": "CHEMBL70"}],
                "forms": [], "excluded_target_types": {}}
        return {**base, **over}
    return make

@pytest.fixture
def compound(activity):
    def make(identifier="CNP0000001.0", pains=(), qed=0.7, viol=0, match="exact", **act):
        return {"identifier": identifier,
                "drug_likeness": {"qed": qed, "pains": list(pains),
                                  "lipinski_violations": viol},
                "chembl": {"match": match, "evidence_level":
                           "compound" if match == "exact" else "skeleton",
                           "forms_in_chembl": None if match == "exact" else 6},
                "activity": activity(**act)}
    return make
```

```python
# tests/test_verdict.py
def test_approved_drug_requires_exact_match(compound):
    c = compound(match="exact", max_phase=4.0, forms=[{"chembl_id": "CHEMBL70",
                 "first_approval": 1984, "pref_name": "MORPHINE", "max_phase": 4.0}])
    assert verdict(c, {})["verdict"] == "APPROVED DRUG"

def test_connectivity_match_cannot_reach_approved_drug(compound):
    """The top tier is closed to skeleton-level evidence even at max_phase 4."""
    c = compound(match="connectivity class", max_phase=4.0, evidence_level="skeleton")
    v = verdict(c, {})
    assert v["verdict"] == "SKELETON HAS MEASURED ACTIVITY"
    assert any("isomer" in x for x in v["caveats"])

def test_pains_demotes_measured_activity_to_artifact(compound):
    c = compound(pains=["catechol_A(92)"], proteins_at_1uM_or_better=8)
    assert verdict(c, {})["verdict"] == "PROBABLY AN ASSAY ARTIFACT"

def test_screening_only_potency_is_an_artifact(compound):
    c = compound(screening_only=True, proteins_at_1uM_or_better=3)
    assert verdict(c, {})["verdict"] == "PROBABLY AN ASSAY ARTIFACT"

def test_twenty_potent_unrelated_proteins_is_an_artifact(compound):
    c = compound(proteins_at_1uM_or_better=20)
    assert verdict(c, {})["verdict"] == "PROBABLY AN ASSAY ARTIFACT"

def test_measured_but_weak_is_not_nothing_measured(compound):
    """Something WAS measured and it was weak. Calling that an absence is false."""
    c = compound(proteins_with_potency=2, proteins_at_1uM_or_better=0)
    assert verdict(c, {})["verdict"] == "MEASURED, NOT ACTIVE"

def test_tested_without_a_potency_value_is_not_called_measured(compound):
    c = compound(proteins_tested=1, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[])
    v = verdict(c, {})
    assert v["verdict"] == "NOTHING MEASURED"
    assert "not one record carries a potency value" in " ".join(v["because"])

def test_no_chembl_record_is_nothing_measured(compound):
    c = compound(match="not in ChEMBL", state="no ChEMBL record", best=[])
    assert verdict(c, {})["verdict"] == "NOTHING MEASURED"

def test_precursor_when_skeleton_family_holds_a_drug(compound):
    c = compound(identifier="CNP0144618.4", proteins_tested=1,
                 proteins_with_potency=0, proteins_at_1uM_or_better=0, best=[])
    v = verdict(c, {"CNP0144618": "morphine (CHEMBL70)"})
    assert v["verdict"] == "PRECURSOR TO A KNOWN DRUG"

def test_strong_activity_in_a_drug_family_is_flagged_not_a_new_lead(compound):
    c = compound(identifier="CNP0261583.1", proteins_at_1uM_or_better=11)
    v = verdict(c, {"CNP0261583": "Talwin (CHEMBL100116)"})
    assert v["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"
    assert any("NOT a new lead" in x for x in v["caveats"])

def test_outage_yields_no_verdict_not_a_finding(compound):
    c = compound(state="ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')")
    v = verdict(c, {})
    assert v["verdict"] == "NO VERDICT"
    assert any("outage" in x for x in v["caveats"])
```

- [ ] **Step 2: Run to verify they pass against current code**

Run: `.venv/Scripts/python -m pytest tests/test_verdict.py -v`
Expected: all PASS. These pin existing behaviour, so a failure here means the test encodes the wrong expectation — fix the test, not `chain.py`.

- [ ] **Step 3: Commit**

```bash
git add tests/conftest.py tests/test_verdict.py
git commit -m "test: pin every branch of verdict()"
```

---

## Task 2: Pin `measured_activity()` with tests

**Files:**
- Create: `tests/test_measured_activity.py`

**Interfaces:**
- Consumes: `server.chain.measured_activity(chembl: dict, targets: dict[str, dict]) -> dict`; `server.chain._form_stats(form: dict, targets: dict[str, dict]) -> dict`.
- Produces: three builders added to `conftest.py`, reused by Task 4:
  - `targets(spec: dict) -> dict` — keys are target ids; a value is either a type string (organism defaults to `"Homo sapiens"`) or a `(type, organism)` tuple. Returns the shape `step3_targets` returns: `{"target_chembl_id", "target_type", "pref_name", "organism", "target_components"}`.
  - `act(target_id: str, pchembl: float | None, standard_type: str) -> dict` — one activity record.
  - `form(chembl_id: str, activities: list[dict], complete: bool = True, max_phase: float | None = None) -> dict` — `{"molecule": {...}, "activities": [...], "complete": bool}`.

- [ ] **Step 1: Write the failing tests**

Add the three builders named in Interfaces above to `conftest.py` first; the tests below use all of them.

```python
# tests/test_measured_activity.py
def test_only_single_protein_targets_are_counted(form, targets):
    """Cell lines and ORGANISM entries make raw target counts meaningless."""
    t = targets({"CHEMBL233": "SINGLE PROTEIN", "CHEMBL999": "CELL-LINE",
                 "CHEMBL888": "ORGANISM"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("CHEMBL70", [act("CHEMBL233", 8.0, "Ki"), act("CHEMBL999", 9.9, "IC50"),
                          act("CHEMBL888", 9.9, "IC50")])]}, t)
    assert m["proteins_tested"] == 1
    assert m["records_all"] == 3 and m["records_single_protein"] == 1
    assert m["excluded_target_types"] == {"CELL-LINE": 1, "ORGANISM": 1}

def test_incomplete_activities_is_an_outage_not_an_absence(form, targets):
    m = measured_activity({"match": "exact", "evidence_level": "compound",
                           "forms": [form("CHEMBL70", [], complete=False)]}, targets({}))
    assert m["state"].startswith("ChEMBL DID NOT ANSWER")

def test_target_missing_from_the_target_lookup_is_an_outage(form, targets):
    """A target id we could not resolve means the picture is incomplete."""
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("CHEMBL70", [act("CHEMBL_UNKNOWN", 8.0, "Ki")])]}, targets({}))
    assert m["state"].startswith("ChEMBL DID NOT ANSWER")

def test_connectivity_class_aggregates_every_form_and_keeps_the_range(form, targets):
    t = targets({"CHEMBL233": "SINGLE PROTEIN", "CHEMBL270": "SINGLE PROTEIN"})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 2, "forms": [
            form("CHEMBL70", [act("CHEMBL233", 9.85, "Ki")], max_phase=4.0),
            form("CHEMBL409938", [act("CHEMBL270", 9.49, "IC50")])]}, t)
    assert m["evidence_level"] == "skeleton"
    assert m["proteins_tested"] == 2
    assert [f["top_pchembl"] for f in m["forms"]] == [9.85, 9.49]
    assert m["max_phase"] == 4.0   # the CLASS's phase, marked 4* downstream

def test_best_is_deduplicated_by_target(form, targets):
    t = targets({"CHEMBL233": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("CHEMBL70", [act("CHEMBL233", 7.0, "Ki"), act("CHEMBL233", 9.0, "Ki")])]}, t)
    assert len(m["best"]) == 1 and m["best"][0]["pchembl"] == 9.0

def test_potency_threshold_is_one_micromolar(form, targets):
    t = targets({"CHEMBL233": "SINGLE PROTEIN", "CHEMBL270": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("CHEMBL70", [act("CHEMBL233", 6.0, "Ki"), act("CHEMBL270", 5.99, "Ki")])]}, t)
    assert m["proteins_at_1uM_or_better"] == 1

def test_screening_only_when_every_best_is_a_potency_readout(form, targets):
    t = targets({"CHEMBL233": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("CHEMBL70", [act("CHEMBL233", 8.5, "Potency")])]}, t)
    assert m["screening_only"] is True and m["top_is_screening"] is True

def test_not_in_chembl_is_a_distinct_state(targets):
    m = measured_activity({"match": "not in ChEMBL", "evidence_level": None,
                           "forms": []}, targets({}))
    assert m["state"] == "no ChEMBL record"
```

- [ ] **Step 2: Run to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/test_measured_activity.py -v`
Expected: all PASS against current code.

- [ ] **Step 3: Commit**

```bash
git add tests/conftest.py tests/test_measured_activity.py
git commit -m "test: pin measured_activity aggregation and the outage states"
```

---

## Task 3: Golden snapshot of the CLI render

Tasks 1–2 do **not** protect `render()`, which is what Task 7 changes. This does.

**Files:**
- Create: `tests/test_render_snapshot.py`, `tests/snapshots/papaver-somniferum.render.txt`

**Interfaces:**
- Consumes: `server.chain.render(result: dict, show: str = "", top: int = 20, live: bool = False) -> None` (prints to stdout).
- Produces: the snapshot file, which Task 7 must still satisfy apart from added `headline` lines.

- [ ] **Step 1: Write the test and generate the snapshot**

`render()` with `show="morphine,codeine,papaverine"` needs no network, because those three are in poppy's stored `resolved_names`. That makes the richest part of the output snapshottable offline.

```python
# tests/test_render_snapshot.py
SNAP = pathlib.Path(__file__).parent / "snapshots" / "papaver-somniferum.render.txt"

def test_render_matches_snapshot(poppy, capsys):
    render(poppy, show="morphine,codeine,papaverine", top=20, live=False)
    assert capsys.readouterr().out == SNAP.read_text(encoding="utf-8")

def test_render_makes_no_network_calls(poppy, capsys, monkeypatch):
    monkeypatch.setattr("server.chain.fetch",
                        lambda *a, **k: pytest.fail("render() must not fetch"))
    render(poppy, show="morphine,codeine,papaverine", live=False)
```

Generate the snapshot by writing current stdout to the file; regenerating it is a deliberate, reviewed act, never automatic.

Run: `.venv/Scripts/python server/chain.py --show morphine,codeine,papaverine > tests/snapshots/papaver-somniferum.render.txt`

- [ ] **Step 2: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_render_snapshot.py -v`
Expected: both PASS. If `test_render_makes_no_network_calls` fails, a name is missing from `resolved_names` — fix the fixture, not the test.

- [ ] **Step 3: Commit**

```bash
git add tests/test_render_snapshot.py tests/snapshots/
git commit -m "test: golden snapshot of the CLI render, before the present.py refactor"
```

---

## Task 4: Schema 2 aggregates — what the verdict was computed from

**Files:**
- Modify: `server/chain.py:389-429` (`_form_stats`), `server/chain.py:432-496` (`measured_activity`)
- Create: `tests/test_aggregates.py`

**Interfaces:**
- Produces: `measured_activity()` gains an `"aggregates"` key:
  ```python
  {"single_protein_targets": int, "with_pchembl": int, "at_1uM_or_better": int,
   "best_quantified": {"pchembl": float, "type": str, "target": str,
                       "organism": str, "target_chembl_id": str} | None,
   "best_screening_pchembl": float | None,
   "species": {"human": int, "rat": int, "mouse": int, "other": int},
   "assay_types": {"quantified": int, "screening": int},
   "class_contains_approved_drug": bool}
  ```
  and `"best"` becomes `ranked[:10]`. Task 5 stores this; Task 7 formats it.
- "Screening" means `standard_type == "Potency"`. "Quantified" is everything else. Species keys count **distinct single-protein targets**, not records.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_aggregates.py
def test_best_quantified_excludes_screening_readouts(form, targets):
    """Papaverine's headline 8.55 is a screening readout; its best developed
    assay is 7.77. Storing both is what makes the artifact call auditable."""
    t = targets({"CHEMBL_A": "SINGLE PROTEIN", "CHEMBL_B": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("CHEMBL19224", [act("CHEMBL_A", 8.55, "Potency"),
                             act("CHEMBL_B", 7.77, "IC50")])]}, t)
    agg = m["aggregates"]
    assert agg["best_quantified"]["pchembl"] == 7.77
    assert agg["best_quantified"]["type"] == "IC50"
    assert agg["best_screening_pchembl"] == 8.55

def test_best_quantified_is_none_when_everything_is_screening(form, targets):
    t = targets({"CHEMBL_A": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act("CHEMBL_A", 8.5, "Potency")])]}, t)
    assert m["aggregates"]["best_quantified"] is None

def test_species_breakdown_counts_distinct_targets(form, targets):
    t = targets({"H": ("SINGLE PROTEIN", "Homo sapiens"),
                 "R": ("SINGLE PROTEIN", "Rattus norvegicus"),
                 "M": ("SINGLE PROTEIN", "Mus musculus"),
                 "B": ("SINGLE PROTEIN", "Bos taurus")})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act("H", 8.0, "Ki"), act("H", 7.0, "Ki"), act("R", 8.0, "Ki"),
                   act("M", 8.0, "Ki"), act("B", 8.0, "Ki")])]}, t)
    assert m["aggregates"]["species"] == {"human": 1, "rat": 1, "mouse": 1, "other": 1}

def test_assay_type_breakdown_splits_screening_from_quantified(form, targets):
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act("A", 8.5, "Potency"), act("B", 7.0, "IC50"),
                   act("B", 6.0, "Ki")])]}, t)
    assert m["aggregates"]["assay_types"] == {"quantified": 2, "screening": 1}

def test_class_contains_approved_drug_is_explicit(form, targets):
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 2, "forms": [
            form("CHEMBL70", [act("A", 9.85, "Ki")], max_phase=4.0),
            form("CHEMBL409938", [act("A", 9.49, "IC50")])]}, t)
    assert m["aggregates"]["class_contains_approved_drug"] is True

def test_ten_potency_records_are_kept_not_three(form, targets):
    """Three shows a result; ten shows whether activity clusters or scatters."""
    t = targets({f"T{i}": "SINGLE PROTEIN" for i in range(12)})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act(f"T{i}", 9.0 - i / 10, "Ki") for i in range(12)])]}, t)
    assert len(m["best"]) == 10
    assert m["best"][0]["pchembl"] > m["best"][-1]["pchembl"]
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_aggregates.py -v`
Expected: FAIL with `KeyError: 'aggregates'`, and the top-10 test failing with `3 != 10`.

- [ ] **Step 3: Implement the aggregates**

In `_form_stats`, alongside the existing `best_by_target`, build `best_quantified_by_target` (same reduction, skipping records whose `standard_type == "Potency"`), a `species_by_target` map from each single-protein target's `organism`, and an `assay_type_counts` Counter over single-protein records. Emit all three.

In `measured_activity`, reduce those across forms exactly as `best_by_target` is already reduced, derive `class_contains_approved_drug` from `any(s["max_phase"] is not None and float(s["max_phase"]) >= 4 ...)`, assemble the `aggregates` dict, and change `ranked[:3]` to `ranked[:10]`.

Species buckets: `Homo sapiens` → `human`, `Rattus norvegicus` → `rat`, `Mus musculus` → `mouse`, everything else (including `None`) → `other`.

- [ ] **Step 4: Run the new tests and the pinning tests**

Run: `.venv/Scripts/python -m pytest tests/test_aggregates.py tests/test_measured_activity.py tests/test_verdict.py -v`
Expected: all PASS.

- [ ] **Step 5: Confirm the snapshot is untouched, and understand why**

Corrected during execution — an earlier version of this plan marked the snapshot `xfail` here. That was wrong. `measured_activity()` is called only from `run_chain()` (`chain.py:1094`), on the live path; `render()` displays the **stored** activity dict from the committed result file. So changing how activity is computed cannot change the CLI output until the result file is regenerated, which happens in Task 6.

Run: `.venv/Scripts/python -m pytest tests/ -q`
Expected: **all PASS, no XFAIL.** The snapshot must still match byte-for-byte. If it does not, you have changed something that reaches `render()` directly, which this task should not touch.

- [ ] **Step 6: Commit**

```bash
git add server/chain.py tests/test_aggregates.py
git commit -m "feat: store the aggregates each verdict was computed from, and ten records not three"
```

---

## Task 5: Schema 2 — `headline`, version bump, and refusing schema 1

**Files:**
- Modify: `server/chain.py:542-551` (`VERDICTS`), `:553` (`verdict`), `:674` (`SCHEMA`), `:686-706` (`_compound_record`), `:708-780` (`build_result`), `:863` (`render`)
- Modify: `tests/test_verdict.py`, `tests/snapshots/papaver-somniferum.render.txt`

**Interfaces:**
- Produces: `verdict()` return gains `"headline": str` — one sentence naming the numbers that triggered the verdict. `SCHEMA = "pharmakon/result/2"`. `load_result(path: Path) -> dict` raises `SchemaMismatch` on any other schema. `build_result` keeps the UniProt entries cited by the **top ten** records.

- [ ] **Step 1: Write the failing tests**

```python
# add to tests/test_verdict.py
def test_headline_states_the_numbers_that_triggered_the_verdict(compound):
    c = compound(screening_only=True, proteins_tested=165,
                 proteins_with_potency=39, proteins_at_1uM_or_better=10)
    h = verdict(c, {})["headline"]
    assert h.startswith("Probable assay artifact")
    assert "165 single-protein targets" in h and "39 with potency values" in h
    assert "screening" in h

def test_headline_exists_for_every_verdict(compound):
    for kwargs in [{"match": "not in ChEMBL", "state": "no ChEMBL record", "best": []},
                   {"max_phase": 4.0}, {"proteins_at_1uM_or_better": 0,
                                        "proteins_with_potency": 2}]:
        assert verdict(compound(**kwargs), {})["headline"]
```

```python
# tests/test_app.py (schema guard; the rest of this file arrives in Task 9)
def test_a_schema_1_file_is_refused_not_half_rendered(tmp_path):
    """Poppy's committed file is schema 1 today. Rendering it against schema-2
    expectations would show blanks where numbers belong."""
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"schema": "pharmakon/result/1", "compounds": []}), "utf-8")
    with pytest.raises(SchemaMismatch, match="pharmakon/result/1"):
        load_result(p)
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_verdict.py -k headline tests/test_app.py -v`
Expected: FAIL with `KeyError: 'headline'` and `ImportError` for `SchemaMismatch`.

- [ ] **Step 3: Implement**

Add `headline` to each `return` in `verdict()`, built from `m["aggregates"]`. The artifact sentence is fixed copy: `"Probable assay artifact — {n} single-protein targets, {k} with potency values, best value from a screening assay."` The others follow the same shape: verdict in words, em dash, the numbers.

Add `class SchemaMismatch(Exception)` and `load_result(path: Path) -> dict` to `chain.py`; it reads the JSON and raises unless `schema == SCHEMA`. Point `main()` at it. Set `SCHEMA = "pharmakon/result/2"`.

In `build_result`, widen `referenced` to the accessions cited by all ten `best` entries.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python -m pytest tests/ -v`
Expected: all PASS except `test_render_snapshot.py`, which fails because `headline` adds lines.

- [ ] **Step 5: Run the full suite**

Run: `.venv/Scripts/python -m pytest tests/ -q`
Expected: **all PASS, no XFAIL.** The snapshot still matches: `headline` is added to `verdict()`'s return, and `render()` displays the stored verdict dict from the committed file, which does not carry `headline` until Task 6 regenerates it. If the snapshot fails here, you have changed `render()` itself — which belongs to Task 7, not this task.

**Note for the commit message:** from this commit until Task 6 re-runs poppy, the committed result file is schema 1 and `load_result` refuses it, so the README's `python server/chain.py` fails. Say so in the message. Tests are unaffected — the `poppy` fixture reads the file with `json.loads`, not `load_result`.

- [ ] **Step 6: Commit**

```bash
git add server/chain.py tests/test_verdict.py tests/test_app.py
git commit -m "feat: self-explaining verdict headlines, schema 2, and a loud schema guard"
```

---

## Task 6: Re-run poppy under schema 2

No HTTP calls: the 40 MB cache is warm, so the aggregates recompute from cached responses.

**Files:**
- Modify: `data/results/papaver-somniferum.json`, `tests/snapshots/papaver-somniferum.render.txt`

- [ ] **Step 1: Re-run**

Run: `.venv/Scripts/python server/chain.py "Papaver somniferum" --refresh --show morphine,codeine,papaverine,noscapine,thebaine,oripavine,narceine,sanguinarine`
Expected: the call ledger reports **0 live** calls, every line `from cache`.

- [ ] **Step 2: Verify the committed file**

Check: `schema == "pharmakon/result/2"`; 366 compounds; every survivor with `state == "measured"` has an `aggregates` block; `len(best) <= 10`; morphine `CNP0144618.2` is `APPROVED DRUG` with a `headline`; papaverine `CNP0102713.0` has `best_screening_pchembl == 8.55` and a lower `best_quantified`; file size under 2 MB.

- [ ] **Step 3: Confirm the verdict tally did not move**

Expected, unchanged from schema 1: `NOTHING MEASURED 161, MEASURED ACTIVITY NOT A DRUG 25, MEASURED NOT ACTIVE 25, PROBABLY AN ASSAY ARTIFACT 20, SKELETON HAS MEASURED ACTIVITY 13, APPROVED DRUG 10, PRECURSOR TO A KNOWN DRUG 5`. A moved tally means an aggregate changed a verdict — stop and investigate before continuing.

- [ ] **Step 4: Regenerate the snapshot, read the diff**

**This is the task where the snapshot genuinely changes**, because the committed result file is what `render()` reads and this task rewrites it: `headline` lines appear, `best` grows from three records to ten, and `build_result`'s `referenced` protein set grows with it. There is no `xfail` marker to remove — see Task 4 Step 5. Regenerate:

Run: `.venv/Scripts/python server/chain.py --show morphine,codeine,papaverine > tests/snapshots/papaver-somniferum.render.txt`
Then `git diff` it. **Expected changes, and nothing else — these counts were verified against the committed file before this task ran:**

| Change | Count | Why |
|---|---|---|
| `aggregates` block added | every compound ChEMBL answered for | Task 4; **absent** on the two outage paths, by invariant |
| `assay_types` has three keys | all measured | `quantified` / `screening` / `undeclared` |
| `max_phase` **string → number** | 42 set, 324 `None` | Task 4 coerces at the boundary; `"4.0"` becomes `4.0`. **This one is an expected change to an existing value** |
| `headline` added | every compound with a verdict | new field |
| `best` grown 3 → 10 records | all measured | Task 4 |
| `referenced` protein set grown | — | follows `best` |
| `caveats` **added** | 10 | the "NOT a new lead" family mark now also on `SKELETON HAS MEASURED ACTIVITY` and `PROBABLY AN ASSAY ARTIFACT`; 22/22 family compounds marked, was 12/22 |
| `caveats` **text changed** | 68 | `NOTHING MEASURED` splits four ways by `state` |
| `caveats` unchanged | 93 | the only compounds genuinely absent from ChEMBL keep "nobody has looked" |
| headline leads saying "No data" | 96 | `no ChEMBL record` 93 + `in ChEMBL, nothing measured` 3 |
| headline leads saying otherwise | 65 | `measured` 33 + `records exist, none on a single protein` 32 |

The four-way split must come out as **93 `no ChEMBL record` + 33 `measured` + 32 `records exist, none on a single protein` + 3 `in ChEMBL, nothing measured` = 161**, which is the whole `NOTHING MEASURED` tally.

**Any changed existing number is a bug**, and the verdict tally must be identical on all seven verdicts.

Two expected consequences, neither a defect: the regenerated JSON and snapshot **stop being pure ASCII**, because every headline carries an em dash (U+2014); and `test_render_snapshot.py`'s comment claiming the output is ASCII goes stale — update it rather than leaving a false statement in the file. Inspect this diff with `--regenerate` plus `git diff`, never by reading pytest's failure output, which is a 93 KB bytes repr.

- [ ] **Step 5: Run the full suite**

Run: `.venv/Scripts/python -m pytest tests/ -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add data/results/papaver-somniferum.json tests/snapshots/
git commit -m "data: opium poppy under schema 2, recomputed from cache with no live calls"
```

---

## Task 7: `present.py` — one formatting layer for CLI and page

**Files:**
- Create: `server/present.py`, `tests/test_present.py`
- Modify: `server/chain.py:782-800` (`row`), `:803-861` (`detail`), `:863-986` (`render`)

**Interfaces:**
- Produces:
  ```python
  def compound_view(c: dict, proteins: dict[str, dict]) -> dict
  def plant_view(result: dict) -> dict
  # {"header": ..., "rows": [compound_view...], "steps": [...], "sort_note": str,
  #  "filtered": {...}}
  ```
  `rows` preserves the sort order at `chain.py:917` — `(-proteins_at_1uM_or_better, -proteins_with_potency, label.lower())`, each count defaulting to `-1`. Each row carries `label`.
  `compound_view` returns **unpadded semantic strings** plus `"attrs"`, a dict of `data-` attribute values. Column padding and the 24-character truncation stay in `chain.row()`; they are terminal artifacts and must not reach the page.
- The shared contract covers: verdict name, `headline`, every `because` and `caveat` line, `activity["state"]` text, the `4*` marker, and the "ranges X to Y" line.
- Also produces three test helpers in `conftest.py`, used by the tests below: `find(result, identifier) -> dict` (the compound with that identifier, raising if absent), `c_with_state(state) -> dict` (a compound whose `activity["state"]` is `state`), and `compound_with_nones() -> dict` (a compound whose `name`, `pref_name`, `organism` and `first_approval` are all `None`).
- `attrs` keys: `verdict`, `evidence` (`compound`|`skeleton`|`-`), `pains` (`yes`|`no`), `violations` (int as str), `qed` (float as str), `phase` (str or `-`), `measured` (`yes`|`no`). **No drug-likeness band** — no label that `chain.py` does not compute.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_present.py
def test_the_two_columns_are_separate_values(poppy):
    v = compound_view(find(poppy, "CNP0102713.0"), poppy["proteins"])
    assert "drug_likeness" in v and "activity" in v
    assert not any("score" in k for k in v)      # nothing merges them

def test_skeleton_evidence_marks_max_phase_with_a_star(poppy):
    v = compound_view(find(poppy, "CNP0144618.5"), poppy["proteins"])
    assert v["phase"].endswith("*")
    assert v["attrs"]["evidence"] == "skeleton"

def test_compound_evidence_phase_has_no_star(poppy):
    v = compound_view(find(poppy, "CNP0144618.2"), poppy["proteins"])
    assert v["phase"] == "4.0"

def test_names_are_not_truncated(poppy):
    """row() truncates to 24 chars for the terminal. The page must not."""
    long = next(c for c in poppy["compounds"] if len(c.get("name") or "") > 24)
    assert compound_view(long, poppy["proteins"])["name"] == long["name"]

def test_outage_state_is_not_the_same_string_as_nothing_measured():
    """Review Focus 3: an outage must never read as absence of data."""
    out = compound_view(c_with_state("ChEMBL DID NOT ANSWER (unknown, not "
                                     "'nothing measured')"), {})
    none = compound_view(c_with_state("no ChEMBL record"), {})
    assert out["activity"]["state"] != none["activity"]["state"]
    assert "DID NOT ANSWER" in out["activity"]["state"]
    assert out["attrs"]["measured"] == "no"

def test_none_fields_never_render_as_the_string_None():
    """Review Focus 4: pref_name, organism, first_approval and name are nullable."""
    v = compound_view(compound_with_nones(), {})
    assert "None" not in json.dumps(v)

def test_caveats_survive_into_the_view(poppy):
    v = compound_view(find(poppy, "CNP0144618.5"), poppy["proteins"])
    assert any("isomer" in x for x in v["verdict"]["caveats"])

def test_plant_view_keeps_the_existing_sort_order(poppy):
    """chain.py:917 sorts on (-at_1uM, -with_potency, name), defaulting to -1.
    present.py must not change the order; the CLI snapshot depends on it."""
    keys = [(-r["activity"].get("proteins_at_1uM_or_better", -1),
             -r["activity"].get("proteins_with_potency", -1),
             r["label"].lower()) for r in plant_view(poppy)["rows"]]
    assert keys == sorted(keys)

def test_the_sort_order_is_labelled_as_not_a_score(poppy):
    """Ordering by the activity column is the one place a reader could mistake
    a sort for a ranking, so the page says so, as the terminal does."""
    assert "not a score" in plant_view(poppy)["sort_note"]
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_present.py -v`
Expected: FAIL, `ModuleNotFoundError: server.present`.

- [ ] **Step 3: Implement `present.py`, then refactor `render()` onto it**

Write `compound_view` and `plant_view` first; then rewrite `chain.row`, `chain.detail` and `chain.render` to consume them, keeping every output string identical apart from the `headline` line. Nullable fields collapse to `"-"` or are omitted — never `str(None)`.

- [ ] **Step 4: Run the full suite, snapshot included**

Run: `.venv/Scripts/python -m pytest tests/ -v`
Expected: all PASS, **snapshot byte-identical**. A snapshot failure here means the refactor changed user-visible output; fix the code, not the snapshot.

- [ ] **Step 5: Commit the refactor on its own**

```bash
git add server/present.py server/chain.py tests/test_present.py
git commit -m "refactor: all user-visible formatting into present.py, shared with the CLI"
```

This commit must be a **pure** refactor with a byte-identical snapshot. That is the whole protective value of Task 3's work, and it is why the next step is a separate commit rather than part of this one.

- [ ] **Step 6: Make the headline visible in the CLI — second commit**

Found during Task 6: `render()` never references `headline`, so the self-explaining verdict sentence exists in the committed JSON for all 259 survivors and **is invisible to anyone running the tool**. Three fix rounds of Task 5's work currently reaches no reader.

Now that `present.py` is the single formatting layer, print it from there, so the CLI and the page show the same sentence. Then regenerate the snapshot and **read the diff**: this is the one reviewed moment where a headline's wording meets a human eye in context.

Run: `.venv/Scripts/python tests/test_render_snapshot.py --regenerate` then `git diff`.
Expected: 259 added headline lines and nothing else. The snapshot **stops being pure ASCII here**, because every headline carries an em dash — check `tests/test_render_snapshot.py`'s comment about encoding says what is now true, in whichever direction it needs correcting.

```bash
git add server/present.py server/chain.py tests/snapshots/ tests/test_render_snapshot.py
git commit -m "feat: the CLI prints each verdict's headline, from present.py"
```

---

## Task 8: Packaging for the server

Moved forward from the spec's phase 3 because the page cannot run without these installed. The full migration — deleting `requirements.txt`, CI — stays in phase 3.

**Files:**
- Create: `pyproject.toml`, `uv.lock`

- [ ] **Step 1: Write `pyproject.toml`**

`[project]` with `requires-python = ">=3.11"`, dependencies `rdkit`, `fastapi`, `uvicorn[standard]`, `jinja2`; `[dependency-groups] dev = ["pytest", "ruff"]`; `[tool.ruff] line-length = 100`; `[tool.pytest.ini_options] testpaths = ["tests"]`.

- [ ] **Step 2: Lock and sync**

Run: `uv sync`
Expected: `uv.lock` created; exits 0.

- [ ] **Step 3: Verify tests and lint still pass under uv**

Run: `uv run pytest tests/ -q && uv run ruff check .`
Expected: tests PASS. Ruff may report findings in existing code — fix them, or record the rules to ignore in `pyproject.toml` with a one-line reason.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "build: pyproject and lockfile for the server deps"
```

---

## Task 9: The page — FastAPI rendering poppy

**Files:**
- Create: `server/app.py`, `server/templates/{base,index,plant}.html`, `server/static/{app.css,app.js}`
- Modify: `tests/test_app.py`

**Interfaces:**
- Consumes: `present.plant_view`, `present.compound_view`, `chain.load_result`, `chain.RESULTS_DIR`, `chain.slug`.
- Produces: `app` (FastAPI instance); `GET /` and `GET /plant/{slug}`; started by `uv run uvicorn server.app:app`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_app.py (added to the schema guard from Task 5)
client = TestClient(app)

def test_index_lists_the_plants_that_ship_ready():
    r = client.get("/")
    assert r.status_code == 200 and "Papaver somniferum" in r.text

def test_plant_page_renders_the_committed_result():
    r = client.get("/plant/papaver-somniferum")
    assert r.status_code == 200
    assert "APPROVED DRUG" in r.text and "morphine" in r.text

def test_unknown_slug_is_a_helpful_404():
    """Review Focus 2."""
    r = client.get("/plant/does-not-exist")
    assert r.status_code == 404
    assert "papaver-somniferum" in r.text       # names what does exist

def test_response_declares_utf8_and_survives_both_encoding_risks():
    """Review Focus 5. Two different risks: the stereo markup the terminal
    truncates mid-descriptor at 24 chars, and the em dash our own headline
    copy puts in every verdict from Task 6 onward."""
    r = client.get("/plant/papaver-somniferum")
    assert "charset=utf-8" in r.headers["content-type"].lower()
    assert "12~{b}~{S}" in r.text          # markup intact, not cut mid-descriptor
    assert "—" in r.text              # our em dash arrived as an em dash
    assert "â\u0080\u0094" not in r.text   # ...and not as mojibake

def test_rows_carry_filter_attributes_and_no_merged_score():
    r = client.get("/plant/papaver-somniferum")
    assert 'data-verdict="APPROVED DRUG"' in r.text
    assert 'data-evidence="skeleton"' in r.text
    assert "data-band" not in r.text             # no invented classification

def test_page_makes_no_network_calls(monkeypatch):
    monkeypatch.setattr("server.chain.fetch",
                        lambda *a, **k: pytest.fail("the page must not fetch"))
    assert client.get("/plant/papaver-somniferum").status_code == 200

def test_skeleton_rows_show_a_starred_phase():
    r = client.get("/plant/papaver-somniferum")
    assert "4.0*" in r.text
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_app.py -v`
Expected: FAIL, `ModuleNotFoundError: server.app`.

- [ ] **Step 3: Implement the app and templates**

`app.py` mounts `server/static`, configures `Jinja2Templates`, and serves the two routes. `/` lists `RESULTS_DIR.glob("*.json")`. `/plant/{slug}` loads via `load_result` and passes `plant_view(result)`; a missing file raises `HTTPException(404)` whose detail names the available slugs. Templates place strings from the view model and compute nothing. The table's two columns sit under separate `<th>` groups, never adjacent to a combined figure.

- [ ] **Step 4: Run tests and look at the page**

Run: `uv run pytest tests/ -q`, then `uv run uvicorn server.app:app --port 8000` and open `/plant/papaver-somniferum`.
Expected: tests PASS; morphine's record visible with its verdict, headline and both columns.

- [ ] **Step 5: Commit**

```bash
git add server/app.py server/templates server/static tests/test_app.py
git commit -m "feat: local page rendering a committed plant, verdicts first"
```

---

## Task 10: Click-through evidence and browser-side filtering

**Files:**
- Create: `server/templates/compound.html`
- Modify: `server/app.py`, `server/static/app.js`, `server/static/app.css`, `tests/test_app.py`

**Interfaces:**
- Produces: `GET /plant/{slug}/{compound_id}` returning one compound's evidence; `app.js` exposing filtering that reads `data-` attributes only.

- [ ] **Step 1: Write the failing tests**

```python
def test_compound_page_shows_the_evidence_behind_the_verdict():
    r = client.get("/plant/papaver-somniferum/CNP0144618.2")
    assert r.status_code == 200
    for expected in ["CHEMBL70", "P35372", "Mu-type opioid receptor", "9.85"]:
        assert expected in r.text

def test_connectivity_class_page_shows_every_form_and_the_range():
    r = client.get("/plant/papaver-somniferum/CNP0144618.5")
    assert "6 ChEMBL forms" in r.text
    assert "range" in r.text.lower()
    assert "CHEMBL409938" in r.text and "CHEMBL70" in r.text

def test_compound_page_justifies_the_verdict_from_committed_data():
    """The governing schema rule, as a test."""
    r = client.get("/plant/papaver-somniferum/CNP0102713.0")
    assert "single-protein targets" in r.text
    assert "screening" in r.text.lower()

def test_unknown_compound_id_is_a_404():
    assert client.get("/plant/papaver-somniferum/CNP0000000.0").status_code == 404
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_app.py -k compound -v`
Expected: FAIL with 404s on the real ids.

- [ ] **Step 3: Implement the route, template and filtering**

The route finds the compound by `identifier` in the loaded result and renders `compound_view`. `app.js` reads the filter controls and sets `hidden` on rows whose `data-` attributes do not match; it formats nothing and invents no labels. QED filtering compares `data-qed` as a number against a threshold input.

- [ ] **Step 4: Run tests and exercise the filters in the browser**

Run: `uv run pytest tests/ -q`
Expected: all PASS. Then confirm by hand that filtering to `PROBABLY AN ASSAY ARTIFACT` leaves 20 rows and to `APPROVED DRUG` leaves 10.

- [ ] **Step 5: Commit**

```bash
git add server/app.py server/templates server/static tests/test_app.py
git commit -m "feat: evidence on click, and filtering that only shows and hides"
```

---

## Task 11: Foxglove as the canary

Schema 2 is a one-way door and turmeric is the expensive one, so the first **fresh** plant is the smallest reachable one. White willow is smaller (74 rows) but **cannot run until tiers 2–3 exist** — GBIF returns `matchType: NONE` for *Salix alba*. Do not substitute it.

**Files:**
- Create: `data/results/digitalis-purpurea.json`
- Modify: `tests/test_app.py`

- [ ] **Step 1: Run foxglove end to end**

Run: `uv run python server/chain.py "Digitalis purpurea" --show digoxin,digitoxin,digitoxigenin,gitoxin`
Expected: step 1 ACCEPTED; step 2 reports 217 rows; the run completes and writes `data/results/digitalis-purpurea.json`. 217 is below the 400-compound gate, so no `--yes` is needed.

- [ ] **Step 2: Verify the committed file against the schema**

Check `schema == "pharmakon/result/2"`, an `aggregates` block on every measured survivor, `headline` on every verdict, file under 2 MB, and that the call ledger shows no failures. **If anything in the schema is wrong, fix it and re-run — this is what the canary is for, and it costs one short run instead of four long ones.**

- [ ] **Step 3: Write the test that the page renders a second plant**

```python
def test_a_second_plant_renders_from_its_committed_result():
    r = client.get("/plant/digitalis-purpurea")
    assert r.status_code == 200 and "Digitalis purpurea" in r.text

def test_index_now_lists_both_plants():
    body = client.get("/").text
    assert "Papaver somniferum" in body and "Digitalis purpurea" in body
```

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest tests/ -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add data/results/digitalis-purpurea.json tests/test_app.py
git commit -m "data: foxglove under schema 2, the canary before the long pre-runs"
```

---

## Not in this plan

Deferred to the phase-3 plan, in the spec's words:

- Turmeric (645 rows) and aloe (494) pre-runs, both needing `--yes`.
- Name resolution tiers 1–3: the curated alias table, the GBIF agreement rule, the disambiguation screen, the `--usage-key` path — which is what unblocks white willow.
- **The live-run streaming path** (goal 3): `reset_run_state()`, the `fetch()` queue sink, the worker thread, SSE, the cost gate and the cancel route. This appears in neither phase of the spec's build order; it is deferred, not dropped.
- The 107-compound filtered view, compound search, the full packaging migration and CI, and the remaining tests.
