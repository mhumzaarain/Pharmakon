"""Pins the aggregates a verdict was computed from.

The governing rule is that the page must be able to justify its own verdict from
committed data alone, so every number the renderer will quote has to be stored,
and the two kinds of evidence -- a developed concentration-response assay and a
screening readout -- have to stay apart. Drug-likeness and measured activity are
never merged into one number anywhere here.
"""
from server import chain
from server.chain import measured_activity


def test_best_quantified_excludes_screening_readouts(form, act, targets):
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


def test_best_quantified_is_none_when_everything_is_screening(form, act, targets):
    t = targets({"CHEMBL_A": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act("CHEMBL_A", 8.5, "Potency")])]}, t)
    assert m["aggregates"]["best_quantified"] is None


def test_species_breakdown_counts_distinct_targets(form, act, targets):
    t = targets({"H": ("SINGLE PROTEIN", "Homo sapiens"),
                 "R": ("SINGLE PROTEIN", "Rattus norvegicus"),
                 "M": ("SINGLE PROTEIN", "Mus musculus"),
                 "B": ("SINGLE PROTEIN", "Bos taurus")})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act("H", 8.0, "Ki"), act("H", 7.0, "Ki"), act("R", 8.0, "Ki"),
                   act("M", 8.0, "Ki"), act("B", 8.0, "Ki")])]}, t)
    assert m["aggregates"]["species"] == {"human": 1, "rat": 1, "mouse": 1, "other": 1}


def test_assay_type_breakdown_splits_screening_from_quantified(form, act, targets):
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN"})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act("A", 8.5, "Potency"), act("B", 7.0, "IC50"),
                   act("B", 6.0, "Ki")])]}, t)
    assert m["aggregates"]["assay_types"] == {"quantified": 2, "screening": 1,
                                              "undeclared": 0}


def test_class_contains_approved_drug_is_explicit(form, act, targets):
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 2, "forms": [
            form("CHEMBL70", [act("A", 9.85, "Ki")], max_phase=4.0),
            form("CHEMBL409938", [act("A", 9.49, "IC50")])]}, t)
    assert m["aggregates"]["class_contains_approved_drug"] is True


def test_ten_potency_records_are_kept_not_three(form, act, targets):
    """Three shows a result; ten shows whether activity clusters or scatters."""
    t = targets({f"T{i}": "SINGLE PROTEIN" for i in range(12)})
    m = measured_activity({"match": "exact", "evidence_level": "compound", "forms": [
        form("X", [act(f"T{i}", 9.0 - i / 10, "Ki") for i in range(12)])]}, t)
    assert len(m["best"]) == 10
    assert m["best"][0]["pchembl"] > m["best"][-1]["pchembl"]


# --- the rest of the aggregates, and the boundary coercion of max_phase -------

def exact(*forms):
    return {"match": "exact", "evidence_level": "compound", "forms": list(forms)}


def klass(*forms):
    return {"match": "connectivity class", "evidence_level": "skeleton",
            "forms_in_chembl": len(forms), "forms": list(forms)}


def test_counts_in_aggregates_agree_with_the_top_level_counts(form, act, targets):
    """The renderer reads the aggregates; they must not drift from the headline."""
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN", "C": "SINGLE PROTEIN",
                 "X": "CELL-LINE"})
    m = measured_activity(exact(form("X1", [
        act("A", 8.0, "Ki"), act("B", 5.0, "Ki"), act("C", None, "Ki"),
        act("X", 9.9, "IC50")])), t)
    agg = m["aggregates"]
    assert agg["single_protein_targets"] == m["proteins_tested"] == 3
    assert agg["with_pchembl"] == m["proteins_with_potency"] == 2
    assert agg["at_1uM_or_better"] == m["proteins_at_1uM_or_better"] == 1
    assert m["excluded_target_types"] == {"CELL-LINE": 1}  # exclusions stay reported


def test_best_quantified_carries_the_whole_citation(form, act, targets):
    """A stored pchembl with no target or organism cannot justify anything."""
    t = targets({"CHEMBL233": ("SINGLE PROTEIN", "Rattus norvegicus")})
    m = measured_activity(exact(form("CHEMBL70", [act("CHEMBL233", 8.0, "Ki")])), t)
    assert m["aggregates"]["best_quantified"] == {
        "pchembl": 8.0, "type": "Ki", "target": "name of CHEMBL233",
        "organism": "Rattus norvegicus", "target_chembl_id": "CHEMBL233",
        "assay_chembl_id": None, "document_chembl_id": None}


def test_best_quantified_and_screening_reduce_across_forms(form, act, targets):
    """A class's best developed assay may live in a different form than its best
    screening readout; a last-form-wins reduction would lose one of them."""
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN"})
    m = measured_activity(klass(
        form("F1", [act("A", 7.5, "IC50"), act("B", 6.0, "Potency")]),
        form("F2", [act("A", 6.5, "Ki"), act("B", 9.0, "Potency")])), t)
    agg = m["aggregates"]
    assert agg["best_quantified"]["pchembl"] == 7.5
    assert agg["best_quantified"]["type"] == "IC50"
    assert agg["best_screening_pchembl"] == 9.0


def test_screening_readout_is_reported_even_when_a_better_assay_exists(
        form, act, targets):
    """Reducing per target first would hide this target's screening record
    behind its stronger Ki, and report 'nothing was screened'."""
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 9.0, "Ki"),
                                           act("A", 8.0, "Potency")])), t)
    assert m["aggregates"]["best_screening_pchembl"] == 8.0
    assert m["aggregates"]["best_quantified"]["pchembl"] == 9.0


def test_best_screening_pchembl_is_none_when_nothing_was_screened(form, act, targets):
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 7.0, "Ki")])), t)
    assert m["aggregates"]["best_screening_pchembl"] is None


def test_species_and_assay_types_always_carry_every_key(form, targets):
    """Zeroes are a finding too: a missing key would read as 'not looked at'."""
    m = measured_activity(exact(form("X", [])), targets({}))
    assert m["aggregates"]["species"] == {"human": 0, "rat": 0, "mouse": 0, "other": 0}
    assert m["aggregates"]["assay_types"] == {"quantified": 0, "screening": 0,
                                              "undeclared": 0}
    assert m["aggregates"]["best_quantified"] is None
    assert m["aggregates"]["class_contains_approved_drug"] is False


def test_unknown_and_absent_organisms_both_bucket_as_other(form, act, targets):
    t = targets({"N": ("SINGLE PROTEIN", None), "B": ("SINGLE PROTEIN", "Bos taurus")})
    m = measured_activity(exact(form("X", [act("N", 7.0, "Ki"), act("B", 7.0, "Ki")])), t)
    assert m["aggregates"]["species"] == {"human": 0, "rat": 0, "mouse": 0, "other": 2}


def test_species_counts_a_target_once_across_forms(form, act, targets):
    """Two forms tested the same protein: that is one protein, not two."""
    t = targets({"H": ("SINGLE PROTEIN", "Homo sapiens")})
    m = measured_activity(klass(form("F1", [act("H", 7.0, "Ki")]),
                                form("F2", [act("H", 8.0, "Ki")])), t)
    assert m["aggregates"]["species"] == {"human": 1, "rat": 0, "mouse": 0, "other": 0}
    assert m["aggregates"]["single_protein_targets"] == 1


def test_assay_type_counts_are_summed_over_forms_and_skip_non_proteins(
        form, act, targets):
    """Records, not targets; and a cell-line readout is not an assay type we count."""
    t = targets({"A": "SINGLE PROTEIN", "X": "CELL-LINE"})
    m = measured_activity(klass(
        form("F1", [act("A", 7.0, "Ki"), act("A", 8.0, "Potency"), act("X", 9.0, "IC50")]),
        form("F2", [act("A", 6.0, "IC50"), act("A", 5.0, "Potency")])), t)
    assert m["aggregates"]["assay_types"] == {"quantified": 2, "screening": 2,
                                              "undeclared": 0}


def test_class_contains_approved_drug_is_false_below_phase_four(form, act, targets):
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(klass(form("F1", [act("A", 9.0, "Ki")], max_phase=3.0),
                                form("F2", [act("A", 9.0, "Ki")], max_phase=None)), t)
    assert m["aggregates"]["class_contains_approved_drug"] is False


def test_aggregates_are_absent_during_an_outage(form, targets):
    """No aggregate may be invented from an outage; 'unknown' is not 'zero'."""
    m = measured_activity(exact(form("X", [], complete=False)), targets({}))
    assert m["state"].startswith("ChEMBL DID NOT ANSWER")
    assert "aggregates" not in m


# --- the invariant: aggregates are present if and only if ChEMBL answered -----
# "no ChEMBL record" is an ANSWER -- the structure is not in ChEMBL -- so it
# carries zeros. An outage is not an answer, so it carries no aggregates at all.
# Task 7 reads these, so each branch is pinned separately rather than in a loop
# that could pass while one branch is wrong.

def test_no_chembl_record_carries_zeroed_aggregates(targets):
    """ChEMBL answered 'not here'. Zeros are a true statement about that answer,
    and `state` is what distinguishes it from 'we never asked'."""
    m = measured_activity({"match": "not in ChEMBL", "evidence_level": None,
                           "forms": []}, targets({}))
    assert m["state"] == "no ChEMBL record"
    assert m["aggregates"] == {
        "single_protein_targets": 0, "with_pchembl": 0, "at_1uM_or_better": 0,
        "best_quantified": None, "best_screening_pchembl": None,
        "species": {"human": 0, "rat": 0, "mouse": 0, "other": 0},
        "assay_types": {"quantified": 0, "screening": 0, "undeclared": 0},
        "class_contains_approved_drug": False}


def test_zeroed_aggregates_are_not_a_shared_mutable(targets):
    """Two compounds not in ChEMBL must not share one dict, or writing through
    one record's aggregates would silently rewrite every other one's."""
    absent = {"match": "not in ChEMBL", "evidence_level": None, "forms": []}
    a = measured_activity(absent, targets({}))["aggregates"]
    b = measured_activity(absent, targets({}))["aggregates"]
    assert a == b and a is not b
    assert a["species"] is not b["species"]
    a["with_pchembl"] = 99
    a["species"]["human"] = 99
    assert b["with_pchembl"] == 0 and b["species"]["human"] == 0


def test_every_outage_path_carries_no_aggregates(form, act, targets):
    """All four ways ChEMBL can fail to answer. Zeros in any of them would
    assert we know something we do not."""
    cases = {
        "lookup failed": {"match": "lookup failed", "evidence_level": None, "forms": []},
        "no forms": {"match": "exact", "evidence_level": "compound", "forms": []},
        "incomplete": exact(form("X", [], complete=False)),
        "unresolved target": exact(form("X", [act("MISSING", 8.0, "Ki")])),
    }
    for name, chembl in cases.items():
        m = measured_activity(chembl, targets({}))
        assert m["state"].startswith("ChEMBL DID NOT ANSWER"), name
        assert "aggregates" not in m, name


def test_every_answered_state_carries_the_same_aggregate_keys(form, act, targets):
    """One shape for every answer, so Task 7 never needs a .get() fallback that
    would quietly turn a bug into a zero."""
    t = targets({"A": "SINGLE PROTEIN", "X": "CELL-LINE"})
    states = {
        "no ChEMBL record": measured_activity(
            {"match": "not in ChEMBL", "evidence_level": None, "forms": []}, t),
        "in ChEMBL, nothing measured": measured_activity(exact(form("X", [])), t),
        "records exist, none on a single protein": measured_activity(
            exact(form("X", [act("X", 9.0, "IC50")])), t),
        "measured": measured_activity(exact(form("X", [act("A", 9.0, "Ki")])), t),
    }
    expected = set(states["measured"]["aggregates"])
    for state, m in states.items():
        assert m["state"] == state
        assert set(m["aggregates"]) == expected, state
        assert set(m["aggregates"]["species"]) == {"human", "rat", "mouse", "other"}
        assert set(m["aggregates"]["assay_types"]) == {"quantified", "screening",
                                                       "undeclared"}


# --- an undeclared standard_type is never rounded up to the stronger class ----

def test_undeclared_standard_type_is_its_own_bucket_not_quantified(form, act, targets):
    """ChEMBL leaving standard_type unset does not make the record a developed
    concentration-response assay; counting it as 'quantified' overstates it."""
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 7.0, None)])), t)
    assert m["aggregates"]["assay_types"] == {"quantified": 0, "screening": 0,
                                             "undeclared": 1}


def test_undeclared_readout_never_becomes_best_quantified(form, act, targets):
    """The strongest number here is undeclared; best_quantified must stay None
    rather than cite a readout whose assay type nobody recorded."""
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 9.9, None)])), t)
    assert m["aggregates"]["best_quantified"] is None
    assert m["aggregates"]["best_screening_pchembl"] is None
    # It is still measured evidence, and still counted as such.
    assert m["state"] == "measured"
    assert m["aggregates"]["with_pchembl"] == 1
    assert m["aggregates"]["at_1uM_or_better"] == 1


def test_undeclared_record_does_not_outrank_a_weaker_declared_assay(form, act, targets):
    """A 9.9 with no declared type must not displace the 7.0 IC50 that the page
    would cite, even though it is the larger number."""
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 9.9, None), act("B", 7.0, "IC50")])), t)
    assert m["aggregates"]["best_quantified"]["pchembl"] == 7.0
    assert m["aggregates"]["best_quantified"]["type"] == "IC50"
    assert m["aggregates"]["best_quantified"]["target_chembl_id"] == "B"


def test_undeclared_on_the_same_target_does_not_displace_its_declared_best(
        form, act, targets):
    """Within one target: the per-target staging must not let the undeclared 9.9
    in and then win the global maximum."""
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 9.9, None), act("A", 6.5, "Ki")])), t)
    assert m["aggregates"]["best_quantified"] == {
        "pchembl": 6.5, "type": "Ki", "target": "name of A",
        "organism": "Homo sapiens", "target_chembl_id": "A",
        "assay_chembl_id": None, "document_chembl_id": None}


def test_assay_type_buckets_sum_to_the_single_protein_record_count(form, act, targets):
    """The three buckets account for every single-protein record, so no record is
    silently dropped. Non-protein records are excluded from both sides."""
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN", "X": "CELL-LINE"})
    m = measured_activity(klass(
        form("F1", [act("A", 7.0, "Ki"), act("A", 8.0, "Potency"), act("A", None, None),
                    act("X", 9.0, "IC50")]),
        form("F2", [act("B", 6.0, "IC50"), act("B", 5.0, None), act("B", 4.0, "Potency")])), t)
    agg = m["aggregates"]
    assert agg["assay_types"] == {"quantified": 2, "screening": 2, "undeclared": 2}
    assert sum(agg["assay_types"].values()) == m["records_single_protein"] == 6
    assert m["records_all"] == 7  # the CELL-LINE record is counted, never bucketed


def test_best_keeps_one_record_per_target_within_the_top_ten(form, act, targets):
    """Widening to ten must not start showing the same protein twice."""
    t = targets({"A": "SINGLE PROTEIN", "B": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [
        act("A", 9.0, "Ki"), act("A", 8.9, "IC50"), act("A", 8.8, "Ki"),
        act("B", 7.0, "Ki")])), t)
    assert [b["target_chembl_id"] for b in m["best"]] == ["A", "B"]


def test_string_and_float_max_phase_agree(form, act, targets):
    """ChEMBL sends max_phase as a string; the stored class phase is numeric, so
    '4.0' and 4.0 cannot disagree about whether a class contains a drug."""
    t = targets({"A": "SINGLE PROTEIN"})
    as_str = measured_activity(exact(form("X", [act("A", 9.0, "Ki")], max_phase="4.0")), t)
    as_float = measured_activity(exact(form("X", [act("A", 9.0, "Ki")], max_phase=4.0)), t)
    assert as_str["max_phase"] == as_float["max_phase"] == 4.0
    assert isinstance(as_str["max_phase"], float)
    assert as_str["forms"][0]["max_phase"] == 4.0
    assert (as_str["aggregates"]["class_contains_approved_drug"]
            is as_float["aggregates"]["class_contains_approved_drug"] is True)


def test_class_max_phase_compares_numerically_not_lexicographically(form, act, targets):
    """max() over the strings '10' and '4.0' answers '4.0' -- the wrong form's
    phase, feeding both the 4* marker and class_contains_approved_drug."""
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(klass(form("F1", [act("A", 9.0, "Ki")], max_phase="10"),
                                form("F2", [act("A", 9.0, "Ki")], max_phase="4.0")), t)
    assert m["max_phase"] == 10.0
    assert [f["max_phase"] for f in m["forms"]] == [10.0, 4.0]


def test_negative_max_phase_is_not_an_approved_drug(form, act, targets):
    """ChEMBL's -1.0 means 'unknown phase', and the committed data contains it."""
    t = targets({"A": "SINGLE PROTEIN"})
    m = measured_activity(exact(form("X", [act("A", 9.0, "Ki")], max_phase="-1.0")), t)
    assert m["max_phase"] == -1.0
    assert m["aggregates"]["class_contains_approved_drug"] is False


def test_a_failed_target_batch_is_reported_not_swallowed(monkeypatch):
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: None)
    compounds = [{"chembl": {"forms": [{"activities":
                 [{"target_chembl_id": "CHEMBL3397"}]}]}}]
    targets, unanswered = chain.step3_targets(compounds)
    assert targets == {}
    assert unanswered == ["CHEMBL3397"]


def test_the_result_file_states_how_many_targets_went_unanswered(poppy):
    assert poppy["step3_chembl"]["targets_unanswered"] == 0


def test_build_result_records_the_count_of_unanswered_targets():
    result = chain.build_result(
        "x", {}, {}, [], [], {}, {"asked_about": 0, "proteins": {}}, {},
        ["CHEMBL1", "CHEMBL2"])
    assert result["step3_chembl"]["targets_unanswered"] == 2
