"""The one formatting layer, tested against the committed poppy result.

What these tests are for: the CLI and the page (Tasks 9-11) must say the same
thing about the same compound, so every user-visible string comes from
present.py. These tests pin the claims that would be easiest to break while
reformatting -- the two columns stay separate, a skeleton-level phase keeps its
star, a name is never shortened, and the four kinds of nothing never read alike.
"""
import copy
import json
import re

import pytest
from conftest import c_with_state, compound_with_nones, find

from server import chain, present
from server.present import compound_view, plant_view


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


# ------------------------------------------------- the three evidence classes
def test_an_undeclared_record_is_called_undeclared_not_the_other_two():
    """`best[*]["type"]` is nullable: ChEMBL leaves standard_type unset on real
    records. Poppy holds none today (0 of 431), so only a built record proves the
    path. Quantified, screening and undeclared are three different claims about
    what was measured, and the unknown one may not be promoted into either.
    """
    c = c_with_state("measured", records_all=2, records_single_protein=2, proteins_tested=1,
                     proteins_with_potency=1, proteins_at_1uM_or_better=1,
                     best=[{"pchembl": 7.0, "type": None, "target": "Mu-type opioid receptor",
                            "organism": "Homo sapiens", "target_chembl_id": "CHEMBL233",
                            "uniprot": [], "form": "CHEMBL70"}])
    a = compound_view(c, {})["activity"]
    assert a["records"][0]["type"] == "undeclared"
    assert a["records"][0]["assay_class"] == "undeclared"
    assert a["assay_class"] == "undeclared"
    assert "undeclared" in a["strongest"]
    assert a["assay_types"] == {"quantified": 0, "screening": 0, "undeclared": 2}


def test_screening_only_false_is_not_a_claim_that_anything_was_quantified():
    """`screening_only` is False whenever `best` is empty or holds only undeclared
    records -- it means "not all screening", never "therefore quantified". The
    evidence class is read from the records themselves.
    """
    c = c_with_state("measured", screening_only=False, records_all=2, records_single_protein=2,
                     proteins_tested=1, proteins_with_potency=1, proteins_at_1uM_or_better=0,
                     best=[{"pchembl": 5.0, "type": None, "target": "Mu-type opioid receptor",
                            "organism": "Homo sapiens", "target_chembl_id": "CHEMBL233",
                            "uniprot": [], "form": "CHEMBL70"}])
    a = compound_view(c, {})["activity"]
    assert a["screening_only"] is False
    assert a["assay_class"] == "undeclared"
    assert a["assay_types"]["quantified"] == 0
    assert "quantified" not in a["summary"]


def test_a_screening_readout_is_still_named_potency(poppy):
    """The third class keeps ChEMBL's own word, because the terminal has always
    printed it and 'screening' would be this tool editing a database's label."""
    a = compound_view(find(poppy, "CNP0102713.0"), poppy["proteins"])["activity"]
    assert a["records"][0]["type"] == "Potency"
    assert a["records"][0]["assay_class"] == "screening"


def test_the_shared_vocabulary_is_one_definition_not_two_copies():
    """The dependency runs one way -- chain.py imports present.py, never the
    reverse, so that `python server/chain.py` still works with only server/ on
    sys.path -- which lets everything both files need be defined once here and
    re-exported there. `is` rather than `==`: a copy could drift, the same object
    cannot."""
    from server import present
    assert chain.SCREENING_TYPE is present.SCREENING_TYPE
    assert chain.NO_DATA_SENTENCES is present.NO_DATA_SENTENCES
    assert chain.NO_POTENCY_REASONS is present.NO_POTENCY_REASONS
    assert chain.VERDICTS is present.VERDICTS
    assert chain.DASH is present.DASH
    assert chain.label is present.label
    # The two no-data tables are keyed on the same four `activity.state` values
    # and a reader gets one of each on the same row. Asserted so a fifth state
    # declared in one cannot ship missing from the other -- which would be a
    # KeyError in a chain run, from the loud raise each lookup makes.
    assert set(present.NO_POTENCY_REASONS) == set(present.NO_DATA_SENTENCES)


# --------------------------------------- no Python object reaches a reader
def test_counts_prose_is_deterministic_and_never_a_dict_repr():
    assert present.counts_prose({"B": 1, "C": 3, "A": 1}) == "3 C, 1 A, 1 B"
    assert present.counts_prose({}) == "nothing"
    # "; " where a name holds a comma of its own, so the separators stay legible.
    assert present.counts_prose({"MEASURED, NOT ACTIVE": 2, "NO POTENCY MEASURED, DRUG-LIKE": 9},
                                separator="; ") == (
        "9 NO POTENCY MEASURED, DRUG-LIKE; 2 MEASURED, NOT ACTIVE")


def test_the_three_count_mappings_read_as_prose(poppy):
    """These three fields reach a reader directly, and the page will render them
    into markup: a dict repr there is literal Python syntax on the screen."""
    view = plant_view(poppy)
    by_type = next(line for s in view["steps"] if s["key"] == "chembl"
                   for line in s["lines"] if line.startswith("distinct targets seen"))
    tally = view["verdicts"]["tally_line"]
    excluded = compound_view(find(poppy, "CNP0102713.0"),
                             poppy["proteins"])["activity"]["excluded_line"]
    for line in (by_type, tally, excluded):
        assert "{" not in line and "'" not in line   # a dict repr shows both
    assert "439 SINGLE PROTEIN, 160 CELL-LINE" in by_type
    assert tally.startswith(
        "across all 259 survivors: 105 NO POTENCY MEASURED, DRUG-LIKE; "
        "56 NO POTENCY MEASURED, NOT DRUG-LIKE; ")
    assert "1607 ORGANISM" in excluded
    # The numbers stay available as numbers, so nothing has to parse the prose.
    assert view["verdicts"]["tally"]["NO POTENCY MEASURED, DRUG-LIKE"] == 105
    assert view["verdicts"]["tally"]["NO POTENCY MEASURED, NOT DRUG-LIKE"] == 56


def test_no_count_mapping_anywhere_in_the_plant_view_is_a_dict_repr(poppy):
    """The class, not the instances: every count-by-name tally either reader
    shows reads as prose. "match to ChEMBL", "activity state" and the organism
    counts were the last three, and the organism counts carry weight -- 310
    human against 45 rat is a different claim from the reverse, which is the
    kind of evidence that must not sit behind Python syntax."""
    view = plant_view(poppy)
    lines = [line for s in view["steps"] for line in s["lines"]]
    lines += [s["title"] for s in view["steps"]]
    lines += [view["header"]["provenance"], view["verdicts"]["tally_line"],
              view["filtered"]["buckets_line"], view["sort_note"], view["phase_note"]]
    lines += [b["examples"] for b in view["filtered"]["dropped"]]
    lines += [e["text"] for e in view["ledger"]["entries"]]
    for line in lines:
        assert "{'" not in line and "': " not in line     # a dict repr shows both
    assert "match to ChEMBL: 118 exact, 94 not in ChEMBL, 47 connectivity class" in lines
    assert ("activity state:  128 measured; 94 no ChEMBL record; 34 records exist, none on a "
            "single protein; 3 in ChEMBL, nothing measured") in lines
    assert ("organisms the proteins come from: 310 Homo sapiens, 45 Rattus norvegicus, "
            "18 Mus musculus") in next(line for line in lines if line.startswith("organisms"))


def test_a_sequence_of_numbers_is_prose_and_keeps_its_order():
    """Page sizes are reported in the order the sweeps were made, because that
    order is the fact; `counts_prose`'s largest-first rule would report a
    different run."""
    assert present.number_list([100, 99, 90, 80, 75, 60, 1]) == "100, 99, 90, 80, 75, 60 and 1"
    assert present.number_list([60]) == "60"
    assert present.number_list([]) == ""


def test_the_phase_sentinel_is_rendered_as_unknown_not_as_a_number():
    """ChEMBL writes max_phase -1.0 for a compound it records development for
    without stating the phase. A negative development phase does not exist, so
    -1.0 is a flag, and printing it prints a flag as though it were a
    measurement. It also must not collapse into the "-" of nothing recorded:
    those are two different claims."""
    assert present.phase_value_text(None) == "-"
    assert present.phase_value_text(-1.0) == "?"
    assert present.phase_value_text(4.0) == "4.0"
    assert present.phase_value_text(None) != present.phase_value_text(-1.0)
    # The class marker survives on the sentinel too: whose phase it is, is a
    # separate question from whether the phase is stated.
    assert present.phase_text({"max_phase": -1.0, "evidence_level": "skeleton"}) == "?*"
    assert present.phase_text({"max_phase": -1.0, "evidence_level": "compound"}) == "?"


def test_no_poppy_row_shows_a_negative_phase(poppy):
    rows = plant_view(poppy)["rows"]
    sentinels = [r for r in rows if r["activity"].get("max_phase") == -1.0]
    assert len(sentinels) == 4
    assert all(r["phase"].startswith("?") for r in sentinels)
    assert not any("-1" in r["phase"] for r in rows)
    assert "phase ? means ChEMBL records development whose phase it does not state" \
        in plant_view(poppy)["phase_note"]


def test_a_form_with_no_potency_value_is_not_described_as_None():
    """`per_form_clause` is composed into the result file by chain.verdict() and
    printed from there by both readers, so it is copy and it is built here."""
    clause = present.per_form_clause([
        {"chembl_id": "CHEMBL70", "pref_name": "MORPHINE", "top_pchembl": 9.85},
        {"chembl_id": "CHEMBL1888905", "pref_name": None, "top_pchembl": None}])
    assert clause == ("per form: CHEMBL70/MORPHINE top pChEMBL 9.85; "
                      "CHEMBL1888905 top pChEMBL -")


# Every shape a Python object takes when it is interpolated into a sentence.
# The first version of this guard swept `None` and the two dict signatures only,
# and a reviewer showed it stayed green while `per_form_clause` emitted
# "top pChEMBL [9.49]" -- blind to three quarters of the class it was written
# for, which is worse than no guard, because it reports the class closed.
#
# The bracketed-number patterns require the space after a comma, or the closing
# bracket immediately after the number, and a space or line start before the
# opening bracket. A Python list repr always has both; chemistry has neither --
# "[1,3-benzodioxol" has no space after its comma and "hexacyclo[13.2.2..." has
# a letter before its bracket. 645 strings in this file hold a brace or a
# bracket legitimately and not one of them may fire.
REPR_PATTERNS = (
    (r"\bNone\b", "bare None"),
    (r"\{'", "dict repr"),
    (r"': ", "dict repr"),
    (r"\['", "list of strings"),
    (r"'\]", "list of strings"),
    (r"\('", "tuple repr"),
    (r"(?:^|\s)\[[-+]?\d+(?:\.\d+)?(?:\s*,\s+[-+]?\d+(?:\.\d+)?)*\]", "bracketed number list"),
    (r"(?:^|\s)\[[-+]?\d+(?:\.\d+)?\s*,\s", "bracketed number list"),
    (r"\b(?:True|False)\b", "bare True/False"),
    (r"object at 0x", "object repr"),
    (r"\b(?:Counter|defaultdict)\(|dict_(?:keys|values|items)\(", "container repr"),
)

REPR_SHAPES = (
    ("bare None", "per form: CHEMBL1888905 top pChEMBL None"),
    ("dict repr", "match to ChEMBL: {'exact': 118, 'not in ChEMBL': 94}"),
    ("list of numbers", "union of sweeps at page sizes [100, 99, 90, 80, 75, 60]"),
    ("single-item list", "per form: CHEMBL409938 top pChEMBL [9.49]"),
    ("list of strings", "PAINS substructure ['catechol_A(92)']"),
    ("tuple repr", "the matched pair ('lead', 'caveat')"),
    ("bare bool", "every potency value is a screening readout: False"),
    ("object repr", "<server.chain.Form object at 0x000001D4E9C0>"),
    ("container repr", "by type: Counter({'SINGLE PROTEIN': 439})"),
)


def _stored_sentences(result: dict) -> list:
    """Every string in a result file that Pharmakon composed and a reader is
    shown, each with the path it came from.

    Composed, not passed through. A compound name, an IUPAC name, a SMILES, a
    protein name, a UniProt function or a URL is whatever the database answered,
    carried verbatim on purpose -- PubChem's "~{R}" markup included, which
    test_snapshot_is_lf_utf8_and_keeps_literal_markup requires -- so a bracket in
    one of those is chemistry. Every string below is a sentence this codebase
    builds, which is the only place a repr could be ours.
    """
    out = [("step2_coconut.note", result["step2_coconut"]["note"])]
    for reason in result["filter"]["dropped_by_reason"]:
        out.append((f"filter.dropped_by_reason[{reason[:20]}]", reason))
    for skeleton, named in (result.get("drug_skeletons") or {}).items():
        out.append((f"drug_skeletons.{skeleton}", named))
    for c in result["compounds"]:
        i = c["identifier"]
        if c.get("dropped"):
            out.append((f"{i}.dropped", c["dropped"]))
        v = c.get("verdict") or {}
        if v.get("headline"):
            out.append((f"{i}.verdict.headline", v["headline"]))
        for n, s in enumerate(v.get("because") or []):
            out.append((f"{i}.verdict.because[{n}]", s))
        for n, s in enumerate(v.get("caveats") or []):
            out.append((f"{i}.verdict.caveats[{n}]", s))
    return out


def _repr_hits(sentences) -> list:
    """Every (path, shape, string) where a Python object reached a sentence."""
    return [(path, label, s) for path, s in sentences
            for pattern, label in REPR_PATTERNS if re.search(pattern, s)]


def _every_string(value) -> list:
    """Every string anywhere in a result file, keys included."""
    if isinstance(value, dict):
        return [k for k in value if isinstance(k, str)] + [
            s for v in value.values() for s in _every_string(v)]
    if isinstance(value, list):
        return [s for v in value for s in _every_string(v)]
    return [value] if isinstance(value, str) else []


def test_no_stored_sentence_in_the_result_file_shows_a_python_object(poppy):
    """The committed file holds sentences, and Task 9 renders `because` to a
    reader. A repr frozen into data is a repr presentation cannot reach."""
    sentences = _stored_sentences(poppy)
    # 1 note, 6 drop reasons, 10 named drug families, 107 `dropped` reasons,
    # 259 headlines, 624 `because` lines, 309 caveats. An exact total, because
    # the data is frozen: a change here means the result file moved. It moved in
    # Task 12: 7 rows gained the demoted artifact caveat and 4 MEASURED, NOT
    # ACTIVE rows in a drug family gained the second, weaker family reading
    # beside the restored mark (293 -> 304), while `because` held at 624 -- the
    # 7 each lost an artifact reason and gained the negative-result line. It
    # moved again for the final review's C1: PRECURSOR TO A KNOWN DRUG returned
    # above the unconditional family mark, so all five of poppy's precursor rows
    # shipped without it (304 -> 309).
    assert len(sentences) == 1316
    assert _repr_hits(sentences) == []


@pytest.mark.parametrize("sentence", [s for _, s in REPR_SHAPES],
                         ids=[label for label, _ in REPR_SHAPES])
def test_the_guard_fails_on_every_shape_it_claims_to_cover(poppy, sentence):
    """Proof by injection rather than by reading the patterns. This is how the
    blindness was found: the old guard stayed green with "top pChEMBL [9.49]"
    composed into the data and the snapshot regenerated around it."""
    spoiled = copy.deepcopy(poppy)          # the poppy fixture is session-scoped
    survivor = next(c for c in spoiled["compounds"] if c.get("verdict"))
    survivor["verdict"]["because"][0] = sentence
    hits = _repr_hits(_stored_sentences(spoiled))
    assert hits, f"the guard is blind to {sentence!r}"
    assert all(path.endswith("because[0]") for path, _label, _s in hits)


@pytest.mark.parametrize("location", ["note", "reason", "drug_skeleton", "dropped",
                                      "headline", "because", "caveat"])
def test_every_composed_field_is_inside_the_guard(poppy, location):
    """The other axis: a shape the patterns catch is no use in a field nothing
    reads. The first version of this guard missed the 107 `dropped` strings."""
    spoiled = copy.deepcopy(poppy)
    bad = "top pChEMBL None"
    survivor = next(c for c in spoiled["compounds"] if (c.get("verdict") or {}).get("caveats"))
    if location == "note":
        spoiled["step2_coconut"]["note"] = bad
    elif location == "reason":
        reasons = spoiled["filter"]["dropped_by_reason"]
        reasons[bad] = reasons.pop(next(iter(reasons)))
    elif location == "drug_skeleton":
        spoiled["drug_skeletons"][next(iter(spoiled["drug_skeletons"]))] = bad
    elif location == "dropped":
        next(c for c in spoiled["compounds"] if c.get("dropped"))["dropped"] = bad
    elif location == "headline":
        survivor["verdict"]["headline"] = bad
    elif location == "because":
        survivor["verdict"]["because"][0] = bad
    else:
        survivor["verdict"]["caveats"][0] = bad
    assert _repr_hits(_stored_sentences(spoiled)), f"{location} is outside the guard"


def test_the_guard_does_not_fire_on_the_chemistry_it_has_to_carry(poppy):
    """COCONUT and PubChem answer with braces and brackets -- "(^{15}N)", "~{R}",
    "[13CH]#[15N]", "hexacyclo[13.2.2.12,8...]", "[1,3]dioxolo" -- and this tool
    carries them verbatim rather than "fixing" them. A guard that flagged those
    would be turned off within a week."""
    braced = [s for s in _every_string(poppy) if any(ch in s for ch in "{}[]")]
    assert len(braced) == 645
    assert _repr_hits([("chemistry", s) for s in braced]) == []


def test_the_organism_tally_discloses_what_it_leaves_out(poppy):
    """The stored tally is the commonest few, so the proteins it does not account
    for are counted and said. A truncated distribution that does not disclose its
    own truncation reads as complete."""
    line = next(line for s in plant_view(poppy)["steps"] for line in s["lines"]
                if line.startswith("organisms the proteins come from"))
    s4 = poppy["step4_uniprot"]
    assert present._organism_remainder(s4) == s4["returned"] - sum(s4["organisms"].values())
    assert "and 37 more proteins from organisms not listed (the 8 commonest are shown)" in line
    # Nothing to disclose, nothing said.
    assert present._organism_remainder({"returned": 3, "organisms": {"Homo sapiens": 3}}) == 0


def test_an_accession_uniprot_did_not_answer_for_is_not_called_obsolete(poppy):
    """A failure may not be rendered as a fact about the data.

    The shortfall between accessions asked about and proteins returned used to
    be reported whole as "NOT RESOLVED (obsolete or merged)", so a failed
    UniProt batch told a reader those proteins were retired. An outage and a
    dead accession are different claims.
    """
    def step4_line(s4):
        result = dict(poppy, step4_uniprot={**poppy["step4_uniprot"], **s4})
        return next(line for s in plant_view(result)["steps"] for line in s["lines"]
                    if "SINGLE PROTEIN targets asked about" in line)

    # 439 asked about, 430 returned, 9 of them because UniProt did not answer.
    outage = step4_line({"returned": 430, "unanswered": 9})
    assert "9 NOT ANSWERED by UniProt (an outage, not a dead accession)" in outage
    assert "NOT RESOLVED" not in outage

    # Both at once stay two separate claims with their own counts.
    both = step4_line({"returned": 428, "unanswered": 9})
    assert "9 NOT ANSWERED by UniProt (an outage, not a dead accession)" in both
    assert "2 NOT RESOLVED (obsolete or merged)" in both

    # A genuine shortfall with nothing unanswered still reads as it always did.
    assert "3 NOT RESOLVED (obsolete or merged)" in step4_line({"returned": 436,
                                                                "unanswered": 0})
    # And the committed file, where everything was answered, says neither.
    whole = step4_line({})
    assert "NOT RESOLVED" not in whole and "NOT ANSWERED" not in whole


def test_step4_records_the_accessions_uniprot_did_not_answer_for(monkeypatch):
    """`(data or {})` swallowed the failure, so the count simply came out short."""
    from server import chain
    targets = {"CHEMBL1": {"target_type": "SINGLE PROTEIN",
                           "target_components": [{"accession": "P00001"},
                                                 {"accession": "P00002"}]}}
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: None)
    s4 = chain.step4_uniprot(targets)
    assert s4["asked_about"] == 2 and s4["proteins"] == {}
    assert s4["unanswered"] == ["P00001", "P00002"]

    # It answers: one protein is there, and nothing is claimed about the other.
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: {"results": [
        {"primaryAccession": "P00001", "entryType": "UniProtKB reviewed (Swiss-Prot)"}]})
    s4 = chain.step4_uniprot(targets)
    assert list(s4["proteins"]) == ["P00001"] and s4["unanswered"] == []


# --------------------------------------------------- the count and its noun
def test_agree_makes_the_noun_follow_the_count():
    assert present.agree(1, "protein") == "1 protein"
    assert present.agree(0, "protein") == "0 proteins"
    assert present.agree(48, "protein") == "48 proteins"
    # A phrase pluralises its head, not its first word.
    assert present.agree(1, "single protein") == "1 single protein"
    assert present.agree(6, "ChEMBL form") == "6 ChEMBL forms"
    assert present.agree(1, "Lipinski violation") == "1 Lipinski violation"


def test_agree_is_a_rule_and_not_a_list_of_remembered_words():
    """A table of nouns is the list somebody remembered; the next count
    interpolated beside an unlisted one reads "1 forms" again."""
    assert present.agree(2, "pass") == "2 passes"
    assert present.agree(2, "match") == "2 matches"
    assert present.agree(2, "box") == "2 boxes"
    assert present.agree(2, "assay") == "2 assays"        # vowel + y
    assert present.agree(2, "entry") == "2 entries"       # consonant + y
    # The one escape hatch, for a word the rule cannot know about.
    assert present.agree(2, "commonest", plural="commonest") == "2 commonest"


def test_agree_is_right_about_the_words_this_domain_actually_uses():
    """The rule alone made "specieses", and `species` is the word GBIF answers
    the first question of every run with. A rule that is wrong on a live word
    fails in the place a reader is most likely to look, so the irregulars this
    vocabulary contains are looked up before the rule runs."""
    assert present.agree(1, "species") == "1 species"       # same in both numbers
    assert present.agree(3, "species") == "3 species"
    assert present.agree(2, "series") == "2 series"
    assert present.agree(2, "genus") == "2 genera"
    assert present.agree(2, "taxon") == "2 taxa"
    assert present.agree(2, "leaf") == "2 leaves"
    assert present.agree(2, "criterion") == "2 criteria"
    assert present.agree(2, "index") == "2 indices"
    # -sis -> -ses is a rule, so it holds for the next such word as well.
    assert present.agree(2, "analysis") == "2 analyses"
    assert present.agree(2, "basis") == "2 bases"
    assert present.agree(2, "hypothesis") == "2 hypotheses"
    # A phrase pluralises its head, irregular or not.
    assert present.agree(2, "plant species") == "2 plant species"
    assert present.agree(2, "ChEMBL analysis") == "2 ChEMBL analyses"
    # The noun lookup must not reach the verb: "indexes" is the verb's plural.
    assert present.agree(1, "record", "index") == "1 record indexes"
    assert present.agree(1, "analysis", "cover") == "1 analysis covers"


def test_agree_makes_the_verb_follow_the_count_too():
    """"1 forms share" has two errors in it, and fixing only the noun leaves
    "1 form share"."""
    assert present.agree(1, "form", "share") == "1 form shares"
    assert present.agree(6, "form", "share") == "6 forms share"
    assert present.agree(1, "activity record", "exist") == "1 activity record exists"
    assert present.agree(1, "form", "are") == "1 form is"
    assert present.agree(3, "form", "are") == "3 forms are"
    assert present.agree(1, "form", "have") == "1 form has"
    assert present.agree(1, "pass", "match") == "1 pass matches"


def test_agree_pads_the_number_only_where_the_terminal_asks_it_to():
    assert present.agree(1, "protein", width=3) == "  1 protein"
    assert present.agree(1, "protein") == "1 protein"


def test_a_count_a_result_file_does_not_carry_still_reaches_the_repr_guard():
    """None is not a count, and this is not the place to decide what it meant.
    Rendering it as the word keeps it visible to the repr guard; raising here, or
    inventing a 0, would hide a missing number behind an exception or a lie."""
    assert present.agree(None, "form", "share") == "None forms share"


# Every string below is one this codebase composes. A compound name, an IUPAC
# name, a protein name, an organism or a UniProt function is whatever a database
# answered and is carried verbatim -- "alpha-1 adrenergic receptors" is a protein
# name, not a sentence of ours, and nothing here may rewrite it.
def _composed_strings(result: dict) -> list[tuple[str, str]]:
    view = plant_view(result)
    out: list[tuple[str, str]] = [("sort_note", view["sort_note"]),
                                  ("phase_note", view["phase_note"]),
                                  ("table.title", view["table"]["title"]),
                                  ("tally_line", view["verdicts"]["tally_line"]),
                                  ("paragraph", view["verdicts"]["paragraph"]),
                                  ("provenance", view["header"]["provenance"]),
                                  ("ledger.note", view["ledger"]["note"] or ""),
                                  ("verdicts_title", present.verdicts_title(1)),
                                  ("lookup_lines", " ".join(present.lookup_lines(1, 1)))]
    out += [(f"column.{k}", v) for k, v in view["table"]["columns"].items()]
    out += [(f"ledger[{e['step']}]", e["text"]) for e in view["ledger"]["entries"]]
    for step in view["steps"]:
        out.append((f"{step['key']}.title", step["title"]))
        out += [(f"{step['key']}.line", line) for line in step["lines"]]
        out += [(f"{step['key']}.reason", b["reason"]) for b in step["dropped"]]
    out.append(("filtered.survivors", view["filtered"]["survivors"]["text"]))
    out.append(("filtered.buckets", view["filtered"]["buckets_line"]))
    for r in view["rows"]:
        i, a, v = r["identifier"], r["activity"], r["verdict"]
        out += [(f"{i}.organisms", r["organisms"]), (f"{i}.phase", r["phase"]),
                (f"{i}.dl.caveat", r["drug_likeness"]["caveat"]),
                (f"{i}.summary", a["summary"]), (f"{i}.counts", a["counts"]),
                (f"{i}.state", a["state"])]
        out += [(f"{i}.{k}", a[k]) for k in ("records_line", "tested_line", "excluded_line",
                                             "assay_types_line", "class_range", "match_line",
                                             "records_shown_line")
                if a[k]]
        out += [(f"{i}.dl.{c['key']}", c["heading"]) for c in r["drug_likeness"]["all_cells"]]
        out += [(f"{i}.form.{c['key']}", c["heading"]) for f in a["forms"] for c in f["cells"]]
        out += [(f"{i}.form.counts_line", f["counts_line"]) for f in a["forms"]]
        if v:
            out += [(f"{i}.gloss", v["gloss"]), (f"{i}.headline", v["headline"])]
            out += [(f"{i}.because", s) for s in v["because"]]
            out += [(f"{i}.caveat", s) for s in v["caveats"]]
    out += [(f"PAGE.{k}", s) for k, s in present.PAGE.items()]
    # The page's own sentences, which live outside plant_view and were outside
    # this sweep until `result_entry` shipped "1 compounds survive the filter".
    out.append(("result_entry", present.result_entry(result)["text"]))
    out.append(("unknown_plant", present.unknown_plant("x", ["a"])))
    out.append(("unreadable_result", present.unreadable_result("x.json: stale")))
    out += [(f"refusal.{code}", present.refusal(code)) for code in (404, 405, 500)]
    out.append(("page_title", present.page_title("Papaver somniferum")))
    return out


_WORD = r"[A-Za-z][\w.-]*"
_COUNT_OF_ONE = re.compile(rf"(?<![\w.])1 ((?:{_WORD} ){{0,3}}{_WORD})")
# Words that end in s without being plural nouns, so that the sweep reports
# disagreements and not English. The second group is the point of the first:
# after a count of 1 a VERB is supposed to end in s -- "1 form shares" is the
# sentence `agree` exists to produce -- so these are how the sweep tells the
# count's noun from the verb that follows it.
#
# "values" was in this set and should never have been: it is a plural noun, and
# stoplisting it blinded the sweep to exactly the shape chain._counts_phrase
# hand-writes ("1 with potency values"). A stoplist of real nouns is how a sweep
# stops finding the thing it is for.
_NOT_A_PLURAL = {"this", "less", "across", "its", "as", "plus", "minus"}
_SINGULAR_VERBS = {"is", "was", "has", "does", "goes", "shares", "exists", "carries",
                   "reports", "contains", "matches", "means", "says", "holds", "returns",
                   "adds", "gives", "reaches", "sits"}


def _disagreements(s: str) -> list[str]:
    """Every place in `s` where a count of 1 is followed by a plural, and every
    noun hedged as "form(s)" instead of being made to agree."""
    found = [m.group(0) for m in re.finditer(rf"{_WORD}\(s\)", s)]
    for m in _COUNT_OF_ONE.finditer(s):
        words = m.group(1).split()
        for n, word in enumerate(words):
            bare = word.lower().strip(".,;:")
            if bare in _SINGULAR_VERBS:
                continue
            if bare.endswith("s") and not bare.endswith("ss") and bare not in _NOT_A_PLURAL:
                found.append("1 " + " ".join(words[:n + 1]))
                break
    return found


def test_no_count_a_reader_sees_disagrees_with_its_noun(poppy):
    """The class, not the three instances found by reading the page: 208 of these
    shipped in the first version of the page ("1 proteins" 70 times, "1 organisms"
    62). Every sentence here is a careful claim about how much evidence exists,
    and a reader who sees "1 proteins" in the middle of one has a reasonable new
    doubt about the parts they cannot check."""
    hits = [(path, d) for path, s in _composed_strings(poppy) for d in _disagreements(s)]
    assert hits == []


@pytest.mark.parametrize("sentence", [
    "48 proteins, 1 proteins, 1 at <=1uM",
    "1 single proteins tested, 1 with a potency value",
    "1 forms share the connectivity block",
    "tested against 1 single protein(s), but not one record carries a potency value",
    "1 activity records across 1 form(s)",
    "QED 0.7, 1 Lipinski violations",
    "1 compounds survive the filter; databases answered on 2026-12-05",
    "106 single-protein targets, 1 with potency values, and a PAINS substructure",
])
def test_the_sweep_catches_a_reintroduced_disagreement(sentence):
    """Proof by injection rather than by reading the regex: the six shapes that
    actually shipped, the one the page's own index line shipped ("1 compounds
    survive"), and the shape the "values" stoplist used to hide."""
    assert _disagreements(sentence), f"the sweep is blind to {sentence!r}"


def test_the_sweep_does_not_fire_on_english_or_on_a_database_s_own_words(poppy):
    """It must survive the text it has to carry: "1 at 1 uM or better" is a
    count with no noun, and a protein name is not ours to pluralise."""
    for fine in ("1 protein, 1 with potency, 1 at <=1uM",
                 "1 form shares the connectivity block",
                 "measured across 1 ChEMBL form sharing the CNP0144618 connectivity block",
                 "1 single-protein target tested and not one record carries a potency value",
                 "reported in 1 organism"):
        assert _disagreements(fine) == []
    # The function text and names UniProt answered with reach the page untouched
    # and are deliberately outside the sweep.
    functions = [p.get("function") or "" for p in poppy["proteins"].values()]
    assert any(_disagreements(f) for f in functions)


def test_a_pains_hit_renders_as_names_not_a_python_list(capsys):
    """Every poppy compound reached by --show is PAINS-free, so the only proof
    that a hit prints as names is a built one. `pains_text` existing but unused
    was worse than not having it: it looked like this was covered."""
    c = c_with_state("measured")
    c["drug_likeness"]["pains"] = ["catechol_A(92)", "quinone_A(370)"]
    v = compound_view(c, {})
    assert v["drug_likeness"]["pains_text"] == "catechol_A(92), quinone_A(370)"
    assert v["attrs"]["pains"] == "yes"
    chain.detail(c, {})
    out = capsys.readouterr().out
    assert "PAINS catechol_A(92), quinone_A(370)" in out
    assert "['" not in out


def test_a_field_chembl_left_unset_never_reaches_the_screen_as_None(capsys):
    """`max_phase=None` reads as a measurement whose value is None; it means
    ChEMBL records no phase for that form."""
    chain.detail(compound_with_nones(), {})
    out = capsys.readouterr().out
    assert "None" not in out
    # The labels are present's now ("max phase", "ChEMBL id"), because
    # "max_phase=" and "form" were this terminal's own words for them.
    assert "max phase -" in out
    assert "[-]" in out                                   # the record's organism
    assert "ChEMBL id CHEMBL70         name -  " in out   # and its name


def test_the_show_block_prints_the_headline_too(poppy, capsys):
    """--show is the path for someone who cares about one compound, so it is the
    worst place to omit the self-explaining sentence."""
    c = find(poppy, "CNP0102713.0")
    chain.detail(c, poppy["proteins"])
    assert c["verdict"]["headline"] in capsys.readouterr().out


@pytest.mark.parametrize("identifier", ["CNP0102713.0", "CNP0144618.2", "CNP0144618.5"])
def test_the_show_block_says_how_many_records_it_is_showing(poppy, capsys, identifier):
    """Both surfaces disclose their own filtering, in one wording.

    `best` is the ten strongest records, one per protein, and --show printed ten
    of papaverine's 39 proteins with no indication that 29 were left out -- the
    page said so and the terminal did not, which is the same defect as the
    hand-composed "QED 0.70": one surface saying less about the same evidence.
    The sentence is present's, so it cannot be a second wording of it.
    """
    c = find(poppy, identifier)
    a = compound_view(c, poppy["proteins"])["activity"]
    chain.detail(c, poppy["proteins"])
    out = capsys.readouterr().out
    assert a["records_shown_line"]
    assert a["records_shown_line"] in out
    # The line is about the list printed under it, and the list is the one the
    # page shows: as many records as the view holds, no more.
    assert len(a["records"]) == 10
    assert out.count("\n        pChEMBL ") == len(a["records"])
    assert f"each of {len(a['records'])} proteins" in a["records_shown_line"]
    # ...and the counts it states are the ones behind it, not written here twice.
    assert f"{a['proteins_with_potency']} proteins carry" in out
    assert f"{a['records_single_protein']} records exist" in out


# ------------------------------------------------------- the four kinds of nothing
def test_the_four_kinds_of_nothing_all_read_differently():
    """"no data", "no activity", "tested with no number" and "an outage" are four
    separate claims; collapsing any two of them is the defect this project exists
    to avoid."""
    states = ["no ChEMBL record", "in ChEMBL, nothing measured",
              "records exist, none on a single protein", "measured",
              "ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')"]
    seen = [compound_view(c_with_state(s), {})["activity"]["state"] for s in states]
    assert len(set(seen)) == len(states)


def test_a_caveat_is_dropped_only_where_the_headline_states_it_itself():
    """The paired caveat of a NO POTENCY MEASURED lead says what the lead says, so
    printing both is redundant; every other caveat is a qualifier the headline
    does NOT carry, and dropping one would leave a verdict unqualified."""
    lead, paired = present.NO_DATA_SENTENCES["no ChEMBL record"]
    family = ("NOT a new lead: skeleton family CNP0144618 already contains an approved drug "
              "(morphine (CHEMBL70)), so this is a relative of a developed compound, not an "
              "untouched one")
    isomer = "cannot reach the top tier: which isomer this record refers to is unknown"
    v = {"verdict": "NO POTENCY MEASURED, DRUG-LIKE",
         "headline": f"{lead} {present.DASH} this structure is not in ChEMBL, so nothing has "
                     f"been measured on it.",
         "because": [], "caveats": [family, paired, isomer]}
    assert present.caveats_beside(v) == [family, isomer]


def test_a_paired_caveat_beside_a_different_lead_is_kept():
    """Suppression is keyed to the caveat's OWN partner lead. Beside any other
    headline the pair is not a pair, and the caveat is the only thing saying it.
    """
    _measured_lead, paired = present.NO_DATA_SENTENCES["no ChEMBL record"]
    other_lead, _ = present.NO_DATA_SENTENCES["measured"]
    v = {"verdict": "NO POTENCY MEASURED, DRUG-LIKE",
         "headline": f"{other_lead} {present.DASH} 3 single-protein targets tested and not one "
                     f"record carries a potency value.",
         "because": [], "caveats": [paired]}
    assert present.caveats_beside(v) == [paired]


def test_no_caveat_outside_the_four_pairs_is_ever_suppressed(poppy):
    """Over all 259 survivors: the only caveats that may go unprinted are the
    four declared partners, and only beside their own lead. Every family mark,
    artifact warning and isomer caveat survives."""
    survivors = [c for c in poppy["compounds"] if "dropped" not in c]
    dropped, kept = [], 0
    for c in survivors:
        v = c["verdict"]
        beside = present.caveats_beside(v)
        kept += len(beside)
        dropped += [x for x in v["caveats"] if x not in beside]
    assert all(x in present.PAIRED_CAVEAT_LEADS for x in dropped)
    assert len(dropped) == 161 == (
        poppy["verdict_tally"]["NO POTENCY MEASURED, DRUG-LIKE"]
        + poppy["verdict_tally"]["NO POTENCY MEASURED, NOT DRUG-LIKE"])
    # 132 until Task 12 demoted the artifact signal onto 7 MEASURED, NOT ACTIVE
    # rows (+7) and gave the 4 in a drug family the weaker family reading beside
    # the restored "NOT a new lead" mark (+4), then 148 when the final review's
    # C1 fix gave poppy's 5 PRECURSOR rows the family mark they had never
    # carried (+5). All 16 are printed beside their verdict, not suppressed:
    # `dropped` is still only the 161 paired leads.
    assert kept == 148


def test_every_row_keeps_the_caveats_that_qualify_its_verdict(poppy):
    for r in plant_view(poppy)["rows"]:
        for caveat in r["verdict"]["caveats"]:
            if caveat not in present.PAIRED_CAVEAT_LEADS:
                assert caveat in r["verdict"]["caveats_beside"]


def test_an_outage_is_never_counted_as_tested_or_measured():
    c = c_with_state("ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')")
    a = compound_view(c, {})["activity"]
    assert a["measured"] is False
    assert "proteins_tested" not in a      # no count is asserted where none was made
    assert a["assay_types"] is None        # and no aggregates exist to read


# ------------------------------------------------------------------ the plant view
def test_every_survivor_carries_the_headline_a_reader_has_to_see(poppy):
    """Task 5 wrote one self-explaining sentence per verdict and Task 6 froze it
    into the result file. A row without it is a row the page cannot explain."""
    rows = plant_view(poppy)["rows"]
    assert len(rows) == poppy["filter"]["survivors"]
    assert all(r["verdict"]["headline"] for r in rows)


def test_the_filter_table_does_not_shorten_its_examples(poppy):
    """render() clips the example list to 90 characters to fit a terminal line.
    The page gets all of them, for the same reason names are not truncated."""
    view = plant_view(poppy)
    longest = max(view["filtered"]["dropped"], key=lambda d: len(d["examples"]))
    assert longest["examples"] in " ".join(
        b["examples"] for b in view["filtered"]["dropped"])
    assert len(longest["examples"]) > 60


def test_the_class_range_is_labelled_as_a_range_not_one_potency(poppy):
    v = compound_view(find(poppy, "CNP0144618.0"), poppy["proteins"])
    assert "read as a range, not as one compound's potency" in v["activity"]["class_range"]


def test_connectivity_evidence_speaks_about_the_skeleton_not_the_compound(poppy):
    """Confidence rule: connectivity-only evidence may say the skeleton has
    measured activity. It may never say this compound does."""
    v = compound_view(find(poppy, "CNP0144618.5"), poppy["proteins"])
    assert v["attrs"]["evidence"] == "skeleton"
    assert "skeleton has measured activity" in v["verdict"]["headline"].lower()


def test_the_attribute_set_is_exactly_the_agreed_keys(poppy):
    """No drug-likeness band, and no other label chain.py does not compute: a
    `data-` attribute is where an invented verdict would hide."""
    v = compound_view(find(poppy, "CNP0102713.0"), poppy["proteins"])
    assert set(v["attrs"]) == {"verdict", "evidence", "pains", "violations", "qed", "phase",
                               "measured"}
    assert v["attrs"] == {"verdict": "MEASURED ACTIVITY, NOT A DRUG", "evidence": "compound",
                          "pains": "no", "violations": "0", "qed": "0.68", "phase": "3.0",
                          "measured": "yes"}


def test_a_filtered_out_compound_says_so_rather_than_claiming_no_activity(poppy):
    dropped = next(c for c in poppy["compounds"] if "dropped" in c)
    v = compound_view(dropped, poppy["proteins"])
    assert v["activity"]["state"] == "not looked up (filtered out)"
    assert v["verdict"] is None
    assert v["attrs"]["verdict"] == "-"


def test_a_uniprot_200_with_no_results_key_is_not_reported_as_obsolete(monkeypatch, poppy):
    """Review C3, the half 696c8a4 left open.

    `data is None` was handled; `data == {}` was not. `data.get("results", [])`
    yielded nothing, the batch was never added to `unanswered`, and the shortfall
    arithmetic below reported up to 50 live, reviewed SwissProt accessions as
    "NOT RESOLVED (obsolete or merged)" -- telling a reader the accession is dead
    when UniProt had simply not answered.
    """
    from server import chain
    targets = {"CHEMBL1": {"target_type": "SINGLE PROTEIN",
                           "target_components": [{"accession": "P35367"},     # ADRA1A
                                                 {"accession": "P08172"}]}}   # CHRM2
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: {})      # HTTP 200, no `results`
    s4 = chain.step4_uniprot(targets)
    assert s4["asked_about"] == 2 and s4["proteins"] == {}
    assert s4["unanswered"] == ["P08172", "P35367"]
    # And the sentence a reader gets says an outage, not an obsolete accession.
    result = dict(poppy, step4_uniprot={**poppy["step4_uniprot"], "asked_about": 2,
                                        "returned": 0, "unanswered": 2})
    line = next(line for s in plant_view(result)["steps"] for line in s["lines"]
                if "SINGLE PROTEIN targets asked about" in line)
    assert "2 NOT ANSWERED by UniProt (an outage, not a dead accession)" in line
    assert "NOT RESOLVED" not in line and "obsolete" not in line


def _targets_line(result: dict) -> str:
    return next(line for s in plant_view(result)["steps"] if s["key"] == "chembl"
                for line in s["lines"] if line.startswith("distinct targets seen"))


def test_unanswered_target_batches_are_disclosed_as_an_outage(poppy):
    """A batch ChEMBL did not answer for leaves its targets out of the tally; the
    line must say so, as an outage and not as targets that do not exist."""
    result = dict(poppy, step3_chembl={**poppy["step3_chembl"], "targets_unanswered": 3})
    line = _targets_line(result)
    assert "3 target ids NOT ANSWERED by ChEMBL (an outage, not targets that do not exist)" in line


def test_a_complete_target_lookup_says_nothing_about_unanswered(poppy):
    assert "NOT ANSWERED" not in _targets_line(poppy)       # committed value is 0
    old = {k: v for k, v in poppy["step3_chembl"].items() if k != "targets_unanswered"}
    assert "NOT ANSWERED" not in _targets_line(dict(poppy, step3_chembl=old))   # pre-key file
