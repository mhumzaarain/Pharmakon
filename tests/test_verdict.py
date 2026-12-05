"""Pins verdict() as it behaves today, ahead of the present.py refactor."""
import pytest

from server.chain import POTENT, PROMISCUOUS_PROTEINS, VERDICTS, verdict

MORPHINE_FORM = {"chembl_id": "CHEMBL70", "first_approval": 1984,
                 "pref_name": "MORPHINE", "max_phase": 4.0}
CONNECTIVITY_FORMS = [
    {"chembl_id": "CHEMBL70", "pref_name": "MORPHINE", "top_pchembl": 9.1},
    {"chembl_id": "CHEMBL999", "pref_name": None, "top_pchembl": 7.2}]


def test_constants_are_pinned():
    assert POTENT == 6.0
    assert PROMISCUOUS_PROTEINS == 20


def test_verdicts_table_names():
    assert list(VERDICTS) == [
        "APPROVED DRUG", "MEASURED ACTIVITY, NOT A DRUG", "SKELETON HAS MEASURED ACTIVITY",
        "PROBABLY AN ASSAY ARTIFACT", "MEASURED, NOT ACTIVE", "PRECURSOR TO A KNOWN DRUG",
        "NOTHING MEASURED", "NO VERDICT"]


def test_every_verdict_string_verdict_can_return_is_in_the_table():
    """The table is what the CLI and the page look a verdict up in. A verdict
    string missing from it renders as a bare label with no gloss."""
    assert "NO VERDICT" in VERDICTS
    assert len(VERDICTS) == 8


def test_approved_drug_requires_exact_match(compound):
    c = compound(match="exact", max_phase=4.0, forms=[MORPHINE_FORM])
    v = verdict(c, {})
    assert v["verdict"] == "APPROVED DRUG"
    assert v["because"][0] == "ChEMBL max_phase 4.0, first approved 1984"


def test_phase_below_four_is_not_approved(compound):
    c = compound(max_phase=3.0)
    assert verdict(c, {})["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"


def test_connectivity_match_cannot_reach_approved_drug(compound):
    """The top tier is closed to skeleton-level evidence even at max_phase 4."""
    c = compound(match="connectivity class", max_phase=4.0, evidence_level="skeleton",
                 forms=CONNECTIVITY_FORMS)
    v = verdict(c, {})
    assert v["verdict"] == "SKELETON HAS MEASURED ACTIVITY"
    assert any("isomer" in x for x in v["caveats"])
    assert any("6 forms share the connectivity block" in x for x in v["caveats"])
    assert v["because"][0] == "the CNP0000001 connectivity class has measured activity"
    assert v["because"][-1] == ("per form: CHEMBL70/MORPHINE top pChEMBL 9.1; "
                                "CHEMBL999 top pChEMBL 7.2")


def test_exact_strong_activity_is_measured_not_a_drug(compound):
    v = verdict(compound(qed=0.7, viol=0), {})
    assert v["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"
    assert "3 single proteins tested, 2 with a potency value, 1 at 1 uM or better" \
        in v["because"]
    assert "strongest: pChEMBL 8.0 Ki against Mu-opioid [Homo sapiens]" in v["because"]
    assert "drug-like shape: QED 0.7, 0 Lipinski violations" in v["because"]
    assert v["caveats"] == ["worth investigating. Not a claim that it works."]


def test_pains_demotes_measured_activity_to_artifact(compound):
    c = compound(pains=["catechol_A(92)"], proteins_at_1uM_or_better=8)
    v = verdict(c, {})
    assert v["verdict"] == "PROBABLY AN ASSAY ARTIFACT"
    assert "PAINS substructure (catechol_A(92))" in v["because"][0]


def test_pains_without_potency_values_is_not_an_artifact(compound):
    """The artifact test only fires when something was quantified."""
    c = compound(pains=["catechol_A(92)"], proteins_tested=1, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[])
    assert verdict(c, {})["verdict"] == "NOTHING MEASURED"


def test_artifact_outranks_approved_drug(compound):
    c = compound(pains=["quinone_A(370)"], max_phase=4.0, forms=[MORPHINE_FORM])
    assert verdict(c, {})["verdict"] == "PROBABLY AN ASSAY ARTIFACT"


def test_screening_only_potency_is_an_artifact(compound):
    c = compound(screening_only=True, proteins_at_1uM_or_better=3)
    v = verdict(c, {})
    assert v["verdict"] == "PROBABLY AN ASSAY ARTIFACT"
    assert "screening readout" in v["because"][0]


def test_twenty_potent_unrelated_proteins_is_an_artifact(compound):
    v = verdict(compound(proteins_at_1uM_or_better=20), {})
    assert v["verdict"] == "PROBABLY AN ASSAY ARTIFACT"
    assert "potent against 20 unrelated single proteins" in v["because"][0]


def test_nineteen_potent_proteins_is_not_yet_an_artifact(compound):
    c = compound(proteins_at_1uM_or_better=19)
    assert verdict(c, {})["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"


def test_top_screening_record_adds_caveat_without_demoting(compound):
    v = verdict(compound(top_is_screening=True), {})
    assert v["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"
    assert any("screening 'Potency' readout" in x for x in v["caveats"])


def test_measured_but_weak_is_not_nothing_measured(compound):
    """Something WAS measured and it was weak. Calling that an absence is false."""
    c = compound(proteins_with_potency=2, proteins_at_1uM_or_better=0)
    v = verdict(c, {})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    assert v["because"][-1] == "potency values exist but none reaches 1 uM"
    assert v["caveats"] == []


def test_weak_relative_of_a_drug_notes_the_family(compound):
    c = compound(identifier="CNP0144618.9", proteins_at_1uM_or_better=0)
    v = verdict(c, {"CNP0144618": "morphine (CHEMBL70)"})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    assert any("less active relative" in x and "morphine (CHEMBL70)" in x
               for x in v["caveats"])


def test_tested_without_a_potency_value_is_not_called_measured(compound):
    c = compound(proteins_tested=1, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[])
    v = verdict(c, {})
    assert v["verdict"] == "NOTHING MEASURED"
    assert "not one record carries a potency value" in " ".join(v["because"])


def test_no_chembl_record_is_nothing_measured(compound):
    c = compound(match="not in ChEMBL", state="no ChEMBL record", best=[])
    v = verdict(c, {})
    assert v["verdict"] == "NOTHING MEASURED"
    assert v["because"][0] == "no ChEMBL record"


def test_nothing_measured_notes_drug_like_shape_when_qed_high(compound):
    c = compound(state="no ChEMBL record", qed=0.5, viol=1, best=[])
    v = verdict(c, {})
    assert v["because"][1] == "drug-like shape: QED 0.5, 1 Lipinski violations"
    assert v["caveats"] == ["absence of data, not absence of effect: nobody has looked"]


def test_nothing_measured_notes_low_qed(compound):
    c = compound(state="no ChEMBL record", qed=0.49, best=[])
    assert verdict(c, {})["because"][1] == "QED 0.49 is low; shape is not promising either"


def test_precursor_when_skeleton_family_holds_a_drug(compound):
    c = compound(identifier="CNP0144618.4", proteins_tested=1,
                 proteins_with_potency=0, proteins_at_1uM_or_better=0, best=[])
    v = verdict(c, {"CNP0144618": "morphine (CHEMBL70)"})
    assert v["verdict"] == "PRECURSOR TO A KNOWN DRUG"
    assert "approved drug: morphine (CHEMBL70)" in v["because"][1]
    assert any("not a synthetic or biosynthetic route" in x for x in v["caveats"])


def test_unmeasured_compound_in_other_family_is_not_a_precursor(compound):
    c = compound(identifier="CNP0000009.0", state="no ChEMBL record", best=[])
    assert verdict(c, {"CNP0144618": "morphine (CHEMBL70)"})["verdict"] == "NOTHING MEASURED"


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


def test_outage_outranks_pains(compound):
    c = compound(pains=["catechol_A(92)"], state="ChEMBL DID NOT ANSWER (x)")
    assert verdict(c, {})["verdict"] == "NO VERDICT"


def test_poppy_verdicts_rederive_from_stored_evidence(poppy):
    """Real data, real call: verdict() recomputed from each stored compound must
    equal the verdict stored beside it. Not a read of the stored value.

    `headline` is compared separately: the committed file is schema 1 until Task 6
    re-runs the chain, so the stored verdicts do not carry one yet. Everything
    else must still match exactly, and every recomputed verdict must have a
    headline -- including the 94 compounds whose stored activity dict predates
    `aggregates` and so does not contain it.
    """
    compounds = [c for c in poppy["compounds"] if isinstance(c.get("verdict"), dict)]
    assert len(compounds) == 259
    seen = set()
    for c in compounds:
        got = verdict(c, poppy["drug_skeletons"])
        assert {k: v for k, v in got.items() if k != "headline"} \
            == {k: v for k, v in c["verdict"].items() if k != "headline"}, c["identifier"]
        assert got["headline"].endswith("."), c["identifier"]
        seen.add(got["verdict"])
    # NO VERDICT is absent on purpose: every database answered during the committed
    # run, and that verdict exists only for the run where one does not.
    assert seen == set(VERDICTS) - {"NO VERDICT"}


def test_poppy_named_compounds(poppy):
    by_id = {c["identifier"]: c for c in poppy["compounds"]}
    ds = poppy["drug_skeletons"]
    assert verdict(by_id["CNP0144618.2"], ds)["verdict"] == "APPROVED DRUG"
    assert verdict(by_id["CNP0144618.5"], ds)["verdict"] == "SKELETON HAS MEASURED ACTIVITY"
    # papaverine: exact match, but max_phase is "3.0" (a string), so not the top tier
    assert by_id["CNP0102713.0"]["activity"]["max_phase"] == "3.0"
    assert verdict(by_id["CNP0102713.0"], ds)["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"


@pytest.mark.parametrize("phase", ["4.0", 4.0, "4", 4])
def test_approved_drug_accepts_string_or_numeric_max_phase(compound, phase):
    """ChEMBL gives max_phase as a string; verdict() survives on its float() call."""
    c = compound(max_phase=phase, forms=[MORPHINE_FORM])
    assert verdict(c, {})["verdict"] == "APPROVED DRUG"


@pytest.mark.parametrize("phase", ["3.9", 3.9, "0.0"])
def test_max_phase_below_four_in_either_type_is_not_approved(compound, phase):
    assert verdict(compound(max_phase=phase), {})["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"


def test_approved_exact_with_no_potency_data_is_still_approved(compound):
    c = compound(max_phase="4.0", proteins_tested=0, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[], forms=[MORPHINE_FORM])
    v = verdict(c, {})
    assert v["verdict"] == "APPROVED DRUG"
    assert v["because"][0] == "ChEMBL max_phase 4.0, first approved 1984"


def test_approved_without_first_approval_omits_the_year(compound):
    no_year = dict(MORPHINE_FORM, first_approval=None)
    for forms in ([no_year], []):
        v = verdict(compound(max_phase="4.0", forms=forms), {})
        assert v["verdict"] == "APPROVED DRUG"
        assert v["because"][0] == "ChEMBL max_phase 4.0"


# ------------------------------------------------------------------- headlines
# One sentence per verdict, stating the numbers that triggered it. This is the
# primary verdict line the page shows, so it is user-facing copy: the tests below
# pin the numbers, the shape, and the three honesty rules the copy must keep.
MORPHINE_FAMILY = {"CNP0144618": "morphine (CHEMBL70)"}

# (case name, compound kwargs, drug_skeletons) -> one per verdict string.
EVERY_VERDICT = [
    ("APPROVED DRUG", {"max_phase": 4.0, "forms": [MORPHINE_FORM]}, {}),
    ("MEASURED ACTIVITY, NOT A DRUG", {}, {}),
    ("SKELETON HAS MEASURED ACTIVITY",
     {"match": "connectivity class", "evidence_level": "skeleton",
      "forms": CONNECTIVITY_FORMS}, {}),
    ("PROBABLY AN ASSAY ARTIFACT", {"screening_only": True}, {}),
    ("MEASURED, NOT ACTIVE", {"proteins_at_1uM_or_better": 0}, {}),
    ("PRECURSOR TO A KNOWN DRUG",
     {"identifier": "CNP0144618.4", "proteins_tested": 1, "proteins_with_potency": 0,
      "proteins_at_1uM_or_better": 0, "best": []}, MORPHINE_FAMILY),
    ("NOTHING MEASURED", {"match": "not in ChEMBL", "state": "no ChEMBL record"}, {}),
    ("NO VERDICT", {"state": "ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')"}, {}),
]


def _headlines(compound):
    """{verdict string: headline} over one worked case per verdict."""
    out = {}
    for name, kwargs, skeletons in EVERY_VERDICT:
        v = verdict(compound(**kwargs), skeletons)
        assert v["verdict"] == name, f"{name} case now lands on {v['verdict']}"
        out[v["verdict"]] = v["headline"]
    return out


def test_headline_states_the_numbers_that_triggered_the_verdict(compound):
    c = compound(screening_only=True, proteins_tested=165,
                 proteins_with_potency=39, proteins_at_1uM_or_better=10)
    h = verdict(c, {})["headline"]
    assert h.startswith("Probable assay artifact")
    assert "165 single-protein targets" in h and "39 with potency values" in h
    assert "screening" in h


def test_the_artifact_headline_is_the_copy_the_brief_fixes(compound):
    """Fixed copy, pinned character for character: Task 6 commits it as data and
    Tasks 9-10 show it as the primary verdict line."""
    c = compound(screening_only=True, proteins_tested=165,
                 proteins_with_potency=39, proteins_at_1uM_or_better=10)
    assert verdict(c, {})["headline"] == (
        "Probable assay artifact \u2014 165 single-protein targets, 39 with potency "
        "values, best value from a screening assay.")


def test_headline_exists_for_every_verdict(compound):
    got = _headlines(compound)
    assert set(got) == set(VERDICTS)
    for name, h in got.items():
        assert h, name


def test_every_headline_has_the_same_shape(compound):
    """Verdict in words, em dash, then the numbers. One sentence, ending in a stop."""
    for name, h in _headlines(compound).items():
        assert h[0].isupper(), name
        assert " \u2014 " in h, name
        assert h.endswith("."), name
        assert "\n" not in h, name
        assert h.split(" \u2014 ")[0] == h.split(" \u2014 ")[0].rstrip(), name


def test_no_headline_claims_a_compound_will_work_as_a_drug(compound):
    """The strongest claim permitted is "already investigated" or "worth
    investigating". Nothing here may promise efficacy or safety."""
    banned = ["will work", "works as a drug", "effective", "efficacious", "cure",
              "treats", "therapy for", "safe", "promising candidate", "proven"]
    for name, h in _headlines(compound).items():
        low = h.lower()
        for word in banned:
            assert word not in low, f"{name}: {h}"


def test_no_data_and_no_activity_and_an_outage_are_three_different_sentences(compound):
    got = _headlines(compound)
    no_data, no_activity = got["NOTHING MEASURED"], got["MEASURED, NOT ACTIVE"]
    outage = got["NO VERDICT"]
    assert len({no_data, no_activity, outage}) == 3
    assert "not in ChEMBL" in no_data and "no activity" in no_data
    assert "none reaching 1 uM" in no_activity and "negative result" in no_activity
    assert "outage" in outage and "did not answer" in outage
    # The outage sentence must not be dressed up as a measurement of any kind.
    assert "1 uM" not in outage and "potency values" not in outage


def test_the_outage_headline_is_built_without_touching_aggregates(compound):
    """ChEMBL did not answer, so there is no `aggregates` key at all -- the
    invariant at chain.py's _zero_aggregates. A headline that read it would raise,
    and one that printed zeros would assert knowledge we do not have."""
    c = compound(state="ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')")
    assert "aggregates" not in c["activity"]
    h = verdict(c, {})["headline"]
    assert "0 single-protein targets" not in h
    assert "outage" in h


def test_a_headline_survives_an_activity_dict_written_before_aggregates(compound):
    """Schema-1 result files hold no `aggregates`, and test_poppy reruns verdict()
    over 259 of them. The counts are read from the fields beside it in that case."""
    c = compound(proteins_tested=7, proteins_with_potency=4, proteins_at_1uM_or_better=2)
    del c["activity"]["aggregates"]
    h = verdict(c, {})["headline"]
    assert "7 single-protein targets" in h and "4 with potency values" in h
    assert "2 at 1 uM or better" in h


def test_headline_names_the_strongest_value_and_its_assay_class(compound):
    h = verdict(compound(), {})["headline"]
    assert "strongest pChEMBL 8.0 from a Ki assay" in h


@pytest.mark.parametrize("typ,article", [("Ki", "a"), ("Kd", "a"), ("IC50", "an"),
                                         ("EC50", "an"), ("AC50", "an")])
def test_the_assay_class_takes_the_right_article(compound, typ, article):
    """One compound in four in the committed run has an EC50 or AC50 best record.
    "from a EC50 assay" is the kind of seam that tells a reader this was generated
    and not written."""
    best = [{"pchembl": 7.1, "type": typ, "target": "Mu-opioid", "organism": "Homo sapiens",
             "target_chembl_id": "CHEMBL233", "uniprot": [], "form": "CHEMBL70"}]
    assert f"{article} {typ} assay" in verdict(compound(best=best), {})["headline"]


def test_a_single_target_is_not_reported_in_the_plural(compound):
    """One target and one potency value is the common case in this data, so the
    singular has to read as a sentence."""
    c = compound(proteins_tested=1, proteins_with_potency=1, proteins_at_1uM_or_better=1)
    h = verdict(c, {})["headline"]
    assert "1 single-protein target, 1 with a potency value" in h
    assert "targets" not in h and "potency values" not in h


def test_a_single_untested_record_is_not_reported_in_the_plural(compound):
    c = compound(state="records exist, none on a single protein", records_all=1,
                 proteins_tested=0, proteins_with_potency=0, proteins_at_1uM_or_better=0,
                 best=[])
    h = verdict(c, {})["headline"]
    assert "the one activity record ChEMBL holds is not against a single protein" in h
    c = compound(state="records exist, none on a single protein", records_all=4,
                 proteins_tested=0, proteins_with_potency=0, proteins_at_1uM_or_better=0,
                 best=[])
    assert "4 activity records exist and none of them is" in verdict(c, {})["headline"]


def test_headline_calls_an_undeclared_readout_neither_screening_nor_quantified(compound):
    """ChEMBL leaves standard_type unset on some records. An undeclared readout is
    not a screening campaign and not a developed assay; the copy says so."""
    undeclared = [dict(best, type=None) for best in
                  [{"pchembl": 8.0, "type": "Ki", "target": "Mu-opioid",
                    "organism": "Homo sapiens", "target_chembl_id": "CHEMBL233",
                    "uniprot": ["P35372"], "form": "CHEMBL70"}]]
    h = verdict(compound(best=undeclared), {})["headline"]
    assert "assay class" in h
    assert "screening" not in h and "quantified" not in h


def test_the_artifact_headline_names_pains_rather_than_an_assay_it_did_not_see(compound):
    """The artifact verdict has three triggers. The headline must state the one
    that fired: a PAINS compound with no screening readout anywhere must not be
    described as having its best value from a screening assay."""
    c = compound(pains=["catechol_A(92)"], proteins_at_1uM_or_better=8)
    h = verdict(c, {})["headline"]
    assert h.startswith("Probable assay artifact")
    assert "catechol_A(92)" in h
    assert "screening" not in h


def test_the_artifact_headline_states_the_promiscuity_count_when_that_is_the_trigger(compound):
    c = compound(proteins_at_1uM_or_better=20)
    h = verdict(c, {})["headline"]
    assert "20" in h and "implausible for one mechanism" in h
    assert "screening" not in h and "PAINS" not in h


def test_no_headline_merges_drug_likeness_into_the_activity_sentence(compound):
    """Two separate claims, never one score. QED and Lipinski belong to the
    structure; the headline reports what was measured."""
    for _name, h in _headlines(compound).items():
        assert "QED" not in h and "Lipinski" not in h


def test_the_skeleton_headline_keeps_the_claim_at_skeleton_level(compound):
    c = compound(match="connectivity class", evidence_level="skeleton",
                 forms=CONNECTIVITY_FORMS)
    h = verdict(c, {})["headline"]
    assert "skeleton" in h.lower() and "isomer" in h
    assert "2 ChEMBL forms" in h


def test_the_approved_headline_states_the_phase_and_the_year(compound):
    h = verdict(compound(max_phase=4.0, forms=[MORPHINE_FORM]), {})["headline"]
    assert "max phase 4.0" in h and "first approved 1984" in h
    h2 = verdict(compound(max_phase=4.0, forms=[]), {})["headline"]
    assert "max phase 4.0" in h2 and "first approved" not in h2


def test_the_precursor_headline_names_the_family_without_claiming_a_route(compound):
    c = compound(identifier="CNP0144618.4", proteins_tested=1, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[])
    h = verdict(c, MORPHINE_FAMILY)["headline"]
    assert "CNP0144618" in h and "morphine (CHEMBL70)" in h
    assert "not one record carries a potency value" in h
    # "Precursor" is the verdict's label, not a claim about biosynthesis.
    assert "precursor" not in h.lower() and "route" not in h


def test_the_activity_fixture_keeps_aggregates_consistent_with_its_counts(activity):
    """An inconsistent fixture would let a headline state contradictory numbers
    and still pass, so the builder derives `aggregates` from the fields beside it."""
    m = activity(proteins_tested=165, proteins_with_potency=39, proteins_at_1uM_or_better=10)
    assert m["aggregates"]["single_protein_targets"] == 165
    assert m["aggregates"]["with_pchembl"] == 39
    assert m["aggregates"]["at_1uM_or_better"] == 10
    assert sum(m["aggregates"]["assay_types"].values()) == m["records_single_protein"]


def test_the_activity_fixture_omits_aggregates_exactly_when_chembl_did_not_answer(activity):
    assert "aggregates" not in activity(state="ChEMBL DID NOT ANSWER (x)")
    assert activity(state="no ChEMBL record")["aggregates"]["single_protein_targets"] == 0
    assert activity()["aggregates"]["single_protein_targets"] == 3


def test_the_activity_fixture_does_not_promote_a_screening_readout(activity):
    """best_quantified holds a developed assay or nothing. It never holds the
    screening value, which is what chain.py's own aggregates guarantee."""
    m = activity(screening_only=True)
    assert m["aggregates"]["best_quantified"] is None
    assert m["aggregates"]["best_screening_pchembl"] == 8.0
    assert m["aggregates"]["assay_types"]["quantified"] == 0
