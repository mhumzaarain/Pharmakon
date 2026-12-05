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
        "NOTHING MEASURED"]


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
    equal the verdict stored beside it. Not a read of the stored value."""
    compounds = [c for c in poppy["compounds"] if isinstance(c.get("verdict"), dict)]
    assert len(compounds) == 259
    seen = set()
    for c in compounds:
        got = verdict(c, poppy["drug_skeletons"])
        assert got == c["verdict"], c["identifier"]
        seen.add(got["verdict"])
    assert seen == set(VERDICTS)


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
