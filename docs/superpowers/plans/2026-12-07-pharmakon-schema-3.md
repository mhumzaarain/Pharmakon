# Pharmakon schema 3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split `NOTHING MEASURED` into two verdicts that each carry the reason no potency number exists, keep the assay and paper identifiers the chain already fetches, record a target batch that did not answer, and regenerate both committed plants once.

**Architecture:** Every change is to `server/chain.py` (verdict logic, citation fields, step summaries) plus the copy table in `server/present.py`. Tasks 1-3 are pure-function changes verified against synthetic fixtures, leaving the committed result files untouched and the suite green. Task 4 then bumps the schema, rewrites the copy, and regenerates both plants in one reviewable deliverable. No task adds an API call.

**Tech Stack:** Python 3.13, uv, pytest, RDKit, FastAPI (untouched here)

**Spec:** `docs/superpowers/specs/2026-12-07-pharmakon-live-search-design.md` — this plan is plan 1 of the six in its section 8.

**Branch:** `schema-3`, cut from `main` after the 75 commits on `chain-steps-1-4` land.

## Global Constraints

- No model anywhere in the chain; code never invents an identifier.
- `present.py` is the only place anything is formatted; `chain.py` builds verdict dicts, routes format nothing.
- Never commit `.cache/`. Commit only the per-plant artifact in `data/results/`.
- Never commit anything under `plantgraph/`.
- The section heading for the drug-like group must never say "never tested": it says **"no potency measured"**, which is true of every row in it.
- "No data", "no activity" and "a database did not answer" are three distinct claims and must render as three distinct claims.
- Drug-likeness and measured activity stay separate; they are never combined into one score.
- Drug-like means: `lipinski_violations == 0` and `pains == []` and `qed >= 0.5` — the values already stored in `drug_likeness`. No new calculation.
- A PAINS match on a no-potency row sends it to `NOT DRUG-LIKE`; it never earns the artifact verdict, because nothing looked active.
- One separate commit per task, never batched.
- An assertion is not accepted until a mutation has been shown to apply, to compile, to leave the suite collecting, and to produce the value it is believed to produce.

## Review Focus

1. **An `activity.state` value outside the four known ones** must raise, following the existing `NO_DATA_SENTENCES` pattern, not render an empty reason. *(Task 1)*
2. **Boundary values** `qed == 0.5` and `lipinski_violations == 0` are drug-like; `qed == 0.4999` is not. *(Task 1)*
3. **A PAINS match with no potency number** must land in `NOT DRUG-LIKE` and never in `PROBABLY AN ASSAY ARTIFACT`. *(Task 1)*
4. **An outage row (`NO VERDICT`)** must not be swept into either new bucket — the outage branch returns before the split. *(Task 1)*
5. **A cached ChEMBL activity record with no `assay_chembl_id` or `document_chembl_id` key** must yield `None`, not `KeyError`. *(Task 2)*

---

### Task 1: Split the verdict, and make each row say why

**Files:**
- Modify: `server/chain.py` — the `NOTHING MEASURED` return at :1243, and a new helper beside `_no_data_phrase` (:844)
- Test: `tests/test_verdict.py`

**Interfaces:**
- Produces: `no_potency_reason(m: dict) -> str` in `server/chain.py` — the short per-row reason, one of exactly four strings, keyed off `m["state"]`. Raises `KeyError` for any other state.
- Produces: `verdict()` now returns `"NO POTENCY MEASURED, DRUG-LIKE"` or `"NO POTENCY MEASURED, NOT DRUG-LIKE"` in place of `"NOTHING MEASURED"`, with the reason added to the dict as `"no_potency_reason"`.

- [ ] **Step 1: Write the failing tests**

```python
REASONS = {
    "no ChEMBL record": "never tested",
    "in ChEMBL, nothing measured": "in ChEMBL, never tested",
    "measured": "tested, no potency number recorded",
    "records exist, none on a single protein":
        "tested, but never against a single named protein",
}

@pytest.mark.parametrize("state,expected", sorted(REASONS.items()))
def test_no_potency_reason_covers_the_four_states(state, expected):
    assert chain.no_potency_reason({"state": state}) == expected

def test_no_potency_reason_refuses_an_unclassified_state():
    with pytest.raises(KeyError, match="no potency"):
        chain.no_potency_reason({"state": "something nobody declared"})

def test_drug_like_split_and_reason_on_the_row(c_with_state):
    c = c_with_state("no ChEMBL record")
    c["drug_likeness"] = {"qed": 0.5, "lipinski_violations": 0, "pains": []}
    v = chain.verdict(c, {})
    assert v["verdict"] == "NO POTENCY MEASURED, DRUG-LIKE"
    assert v["no_potency_reason"] == "never tested"

@pytest.mark.parametrize("dl", [
    {"qed": 0.4999, "lipinski_violations": 0, "pains": []},
    {"qed": 0.9, "lipinski_violations": 1, "pains": []},
    {"qed": 0.9, "lipinski_violations": 0, "pains": ["quinone_A(370)"]},
])
def test_not_drug_like_when_any_criterion_fails(c_with_state, dl):
    c = c_with_state("measured")
    c["drug_likeness"] = dl
    v = chain.verdict(c, {})
    assert v["verdict"] == "NO POTENCY MEASURED, NOT DRUG-LIKE"
    assert v["no_potency_reason"] == "tested, no potency number recorded"

def test_a_pains_row_with_no_number_is_never_called_an_artifact(c_with_state):
    c = c_with_state("no ChEMBL record")
    c["drug_likeness"] = {"qed": 0.9, "lipinski_violations": 0,
                          "pains": ["quinone_A(370)"]}
    assert chain.verdict(c, {})["verdict"] != "PROBABLY AN ASSAY ARTIFACT"

def test_an_outage_row_is_not_swept_into_either_new_bucket(c_with_state):
    c = c_with_state("ChEMBL did not answer")
    assert chain.verdict(c, {})["verdict"] == "NO VERDICT"
```

The `c_with_state` fixture is in `tests/conftest.py:136`. Check whether it sets
`drug_likeness`; if it does not, these tests set it, as written above.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest tests/test_verdict.py -k "no_potency or drug_like or outage_row" -v`
Expected: FAIL — `no_potency_reason` does not exist; `verdict` still returns `NOTHING MEASURED`.

- [ ] **Step 3: Implement `no_potency_reason(m: dict) -> str`**

Beside `_no_data_phrase` in `server/chain.py`. A module-level dict of the four
states to the four strings above, and a `KeyError` naming the unclassified
state, in the shape `_no_data_sentences` already uses at :838.

- [ ] **Step 4: Split the verdict at `chain.py:1243`**

The branch keeps its `headline`, `because` and `caveats` exactly as they are —
the four-kinds-of-nothing sentence is already correct there. Only the `verdict`
string changes, chosen by the drug-like test in the Global Constraints, and
`"no_potency_reason": no_potency_reason(m)` is added to the returned dict.

- [ ] **Step 5: Update the existing assertions that name the old verdict**

`tests/test_verdict.py` has 17 occurrences of `NOTHING MEASURED` and
`tests/test_present.py` has 8. Each becomes whichever of the two new verdicts
its fixture's `drug_likeness` selects. Do not weaken an assertion to make it
pass: if a fixture has no `drug_likeness`, give it one and say which bucket it
is testing.

- [ ] **Step 6: Run the whole suite**

Run: `uv run pytest -q`
Expected: PASS. The committed result files still say `NOTHING MEASURED` and
nothing yet compares them to `verdict()`'s output, so they stay green until
Task 4.

- [ ] **Step 7: Mutation-check the two new assertions**

Make `no_potency_reason` return the `"measured"` string unconditionally. Confirm
the module still imports, the suite still collects, and
`test_no_potency_reason_covers_the_four_states` fails on three of its four
cases. Revert.

- [ ] **Step 8: Commit**

```bash
git add server/chain.py tests/test_verdict.py tests/test_present.py
git commit -m "feat: no-potency rows say which of the four kinds of nothing they are"
```

---

### Task 2: Keep the assay and the paper

**Files:**
- Modify: `server/chain.py` — `_citation` (:510) and the `ranked` entries in `_form_stats` (:579)
- Test: `tests/test_measured_activity.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: every citation dict — those under `best_quantified_by_target`, and every entry in `ranked` and so in `activity["best"]` — gains `"assay_chembl_id"` and `"document_chembl_id"`, each a string or `None`.

`ACTIVITY_FIELDS` at `chain.py:316` already requests both fields, so the stored
responses contain them and this task adds no API call. That is the reason this
work is in plan 1 rather than later: the schema change is free now.

- [ ] **Step 1: Write the failing test**

```python
def test_citation_carries_the_assay_and_the_paper(act, targets):
    act["assay_chembl_id"] = "CHEMBL751234"
    act["document_chembl_id"] = "CHEMBL1148466"
    stats = chain._form_stats({"molecule_chembl_id": "CHEMBL70",
                               "activities": [act]}, targets)
    cite = stats["ranked"][0]
    assert cite["assay_chembl_id"] == "CHEMBL751234"
    assert cite["document_chembl_id"] == "CHEMBL1148466"

def test_a_record_missing_both_ids_yields_none_not_a_keyerror(act, targets):
    act.pop("assay_chembl_id", None)
    act.pop("document_chembl_id", None)
    cite = chain._form_stats({"molecule_chembl_id": "CHEMBL70",
                              "activities": [act]}, targets)["ranked"][0]
    assert cite["assay_chembl_id"] is None and cite["document_chembl_id"] is None
```

The `act` and `targets` fixtures are at `tests/conftest.py:205` and `:191`. The
`act` fixture must carry a `pchembl_value` and a SINGLE PROTEIN target for the
record to reach `ranked`; confirm it does before writing the body.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest tests/test_measured_activity.py -k "assay" -v`
Expected: FAIL with `KeyError: 'assay_chembl_id'`.

- [ ] **Step 3: Add both fields**

In `_citation`, and in the `ranked` comprehension at :579 which builds its dicts
inline rather than through `_citation`. Read with `.get()`, so a record without
them gives `None`.

- [ ] **Step 4: Run the suite**

Run: `uv run pytest -q`
Expected: PASS.

- [ ] **Step 5: Mutation-check**

Change one `.get("assay_chembl_id")` to `.get("assay_id")`. Confirm the module
imports, the suite collects, and
`test_citation_carries_the_assay_and_the_paper` fails while
`test_a_record_missing_both_ids_yields_none_not_a_keyerror` still passes —
which is the point: the second test cannot detect a wrong key on its own.
Revert.

- [ ] **Step 6: Commit**

```bash
git add server/chain.py tests/test_measured_activity.py
git commit -m "feat: a citation carries its assay and its paper, both already fetched"
```

---

### Task 3: A target batch that did not answer is recorded

**Files:**
- Modify: `server/chain.py` — `step3_targets` (:472) and `build_result`'s `step3_chembl` block (:1387)
- Test: `tests/test_aggregates.py`

**Interfaces:**
- Produces: `step3_targets(compounds: list[dict]) -> tuple[dict[str, dict], list[str]]` — the targets as now, and the target ids of every batch that did not answer. `run_chain` (:1664) unpacks both.
- Produces: `build_result(...)` gains a keyword parameter `targets_unanswered: list[str]`, placed after `drug_skeletons` and before `resolved_names`, and its `step3_chembl` block gains `"targets_unanswered": int` (the list's length).

Today a failed batch `continue`s silently (the comment at :482 records this as
review I2, left open). The protein tally then reads complete when it is not, so
a half-failed run cannot be told from a good one.

- [ ] **Step 1: Write the failing test**

```python
def test_a_failed_target_batch_is_reported_not_swallowed(monkeypatch):
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: None)
    compounds = [{"chembl": {"forms": [{"activities":
                 [{"target_chembl_id": "CHEMBL3397"}]}]}}]
    targets, unanswered = chain.step3_targets(compounds)
    assert targets == {}
    assert unanswered == ["CHEMBL3397"]

@pytest.mark.xfail(reason="the committed files gain this key when Task 4 "
                          "regenerates them at schema 3", strict=True)
def test_the_result_file_states_how_many_targets_went_unanswered(poppy):
    assert poppy["step3_chembl"]["targets_unanswered"] == 0
```

The `xfail` is `strict=True`, so it fails the suite the moment the key appears.
Task 4 removes the marker rather than the test.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest tests/test_aggregates.py -k "unanswered or failed_target" -v`
Expected: FAIL — `step3_targets` returns one value; the key does not exist.

- [ ] **Step 3: Return the unanswered ids and record the count**

`step3_targets` collects the ids of each batch it could not get an answer for
and returns them alongside `targets`. `run_chain` unpacks the pair and passes
the list into `build_result`, which stores its length as `targets_unanswered`.
Keep the existing `continue`: the per-compound `NO VERDICT` protection it
provides is still wanted. This task adds the record, not a new behaviour.

- [ ] **Step 4: Run the suite**

Run: `uv run pytest -q`
Expected: PASS, with the committed-file test reported as `xfail`. Do not drop
that assertion to make the suite green — the marker is what keeps it honest,
and Task 4 removes the marker.

- [ ] **Step 5: Commit**

```bash
git add server/chain.py tests/test_aggregates.py
git commit -m "fix: a target batch that did not answer is counted, not swallowed"
```

---

### Task 4: Schema 3 — the copy, the README, and both plants regenerated

**Files:**
- Modify: `server/chain.py:1289` (`SCHEMA`), `server/present.py:110` (`VERDICTS`)
- Modify: `README.md` — the verdict table (:59, :322), the sentence at :33
- Modify: `data/results/papaver-somniferum.json`, `data/results/digitalis-purpurea.json`
- Modify: `tests/snapshots/papaver-somniferum.render.txt`
- Test: `tests/test_readme.py`, `tests/test_render_snapshot.py`, `tests/test_app.py:217`

**Interfaces:**
- Consumes: the verdict strings from Task 1, the citation fields from Task 2, `targets_unanswered` from Task 3.
- Produces: `SCHEMA == "pharmakon/result/3"`; both committed files at schema 3.

This is one deliverable because none of its parts is reviewable alone: renaming
the copy without regenerating leaves the README's counts describing verdicts the
files do not contain.

- [ ] **Step 1: Replace the `NOTHING MEASURED` entry in `present.VERDICTS`**

Two entries, in the page order the spec's section 7.4 fixes:

```python
"NO POTENCY MEASURED, DRUG-LIKE":
    "drug-shaped, and no potency number exists anywhere for it",
"NO POTENCY MEASURED, NOT DRUG-LIKE":
    "no potency number, and the shape is not promising either",
```

Neither gloss may say "never tested" — it is true of only 58 of poppy's 105.
Leave the long comment at `present.py:88-94` in place and add a line recording
that this split is what it was anticipating.

- [ ] **Step 2: Bump `SCHEMA` to `"pharmakon/result/3"` and update `tests/test_app.py:217`**

- [ ] **Step 3: Regenerate both plants**

```bash
uv run python server/chain.py "Papaver somniferum" --refresh --show morphine,codeine,papaverine,noscapine,thebaine,oripavine,narceine,sanguinarine
uv run python server/chain.py "Digitalis purpurea" --refresh --show digoxin,digitoxin,digitoxigenin,gitoxin
```

The `--show` names must match the `resolved_names` already in each file, or the
regenerated file loses them. There are 1,243 responses in `.cache/`, against
770 + 317 calls for the two plants, so this should make no live call.

- [ ] **Step 4: Verify the regeneration made no live call and the counts are the spec's**

```bash
uv run python -I -c "
import json
for f, dl, nd in [('papaver-somniferum', 105, 56), ('digitalis-purpurea', 12, 114)]:
    d = json.load(open('data/results/'+f+'.json', encoding='utf-8'))
    t = d['verdict_tally']
    assert d['schema'] == 'pharmakon/result/3', d['schema']
    assert sum(r['live'] for r in d['calls']) == 0, 'went live'
    assert t['NO POTENCY MEASURED, DRUG-LIKE'] == dl, t
    assert t['NO POTENCY MEASURED, NOT DRUG-LIKE'] == nd, t
    assert 'NOTHING MEASURED' not in t
    print(f, 'ok')
"
```

Expected: `ok` for both. **If a count differs from 105/56/12/114, stop and
report it rather than editing the expected number** — the spec's whole argument
rests on those four figures, and a mismatch means the drug-like test in Task 1
is not the one that produced them.

- [ ] **Step 5: Update the README's verdict table and its counts**

The table at :59 and the definition table at :322 take the two new rows with
the regenerated counts. The sentence at :33 must not say the group was never
tested; it says no potency number exists, and may add that 58 of the 105 were
never tested at all.

- [ ] **Step 6: Refresh the render snapshot and run the suite**

Run: `uv run pytest -q`
Expected: PASS. Remove Task 3's `xfail` marker on
`test_the_result_file_states_how_many_targets_went_unanswered` in the same
commit — with `strict=True` it fails the suite once the key exists, which is
how you know the regeneration actually added it. Review the snapshot diff line by line before
accepting it: a snapshot is only evidence if someone read what changed.

- [ ] **Step 7: Commit, separately**

```bash
git add server/present.py server/chain.py tests/test_app.py
git commit -m "feat: schema 3 — the two no-potency verdicts and their copy"
git add README.md tests/snapshots/papaver-somniferum.render.txt tests/test_readme.py tests/test_render_snapshot.py
git commit -m "docs: the README's verdict table and counts follow schema 3"
git add data/results/
git commit -m "data: regenerate both plants at schema 3, no live call"
```

---

### Task 5: Point the route-table test at the new spec

**Files:**
- Modify: `tests/test_app.py:1059` (`SPEC`), `:1065` (`DEFERRED`)
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: the `### Routes` block in the new spec, which that test's regex at
  `:1105` reads.

The test reads `2026-12-05-pharmakon-ui-design.md`. Left alone it keeps checking
the old nine-route table, so every route the new spec adds could go missing
without the suite noticing — which is the exact failure this test was written
to prevent.

- [ ] **Step 1: Point `SPEC` at `2026-12-07-pharmakon-live-search-design.md`**

Its route block is under a `### Routes` heading, so the existing regex matches
unchanged. Confirm by running the test.

- [ ] **Step 2: Rewrite `DEFERRED` for the new table**

Every route the new spec names and this branch does not serve needs an entry
with the reason and the plan that owns it — `/compound` and `/kept/{}` are
plan 3; `/run`, `/run/{}`, `/events/{}`, `/run/{}/confirm`, `/run/{}/cancel`,
`/runs` are plan 5; `/disambiguate` is plan 4; `/keep` and `/discard` are
plan 3. Name the plan, not just "deferred".

- [ ] **Step 3: Run the route-table test**

Run: `uv run pytest tests/test_app.py -k route -v`
Expected: PASS, with every unserved route accounted for in `DEFERRED`.

- [ ] **Step 4: Mutation-check that the test reads the new file at all**

Delete one route line from the new spec's `### Routes` block. Confirm the test
fails naming that route. Restore it. If the test still passes, it is reading
the wrong file and Step 1 did not take.

- [ ] **Step 5: Run the suite and commit**

```bash
uv run pytest -q
git add tests/test_app.py
git commit -m "test: the route table under test is the one this branch builds against"
```
