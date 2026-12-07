"""Pins verdict() as it behaves today, ahead of the present.py refactor."""
import collections

import pytest
from conftest import c_with_state, find

from server import chain, present
from server.chain import (
    MARK_EXEMPT_VERDICTS,
    NO_DATA_SENTENCES,
    POTENT,
    PROMISCUOUS_PROTEINS,
    VERDICTS,
    _family_drug,
    _no_data_phrase,
    _no_data_sentences,
    verdict,
)

DRUG_LIKE = "NO POTENCY MEASURED, DRUG-LIKE"
NOT_DRUG_LIKE = "NO POTENCY MEASURED, NOT DRUG-LIKE"
NO_POTENCY = {DRUG_LIKE, NOT_DRUG_LIKE}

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
        "NO POTENCY MEASURED, DRUG-LIKE", "NO POTENCY MEASURED, NOT DRUG-LIKE", "NO VERDICT"]


def test_every_verdict_string_verdict_can_return_is_in_the_table():
    """The table is what the CLI and the page look a verdict up in. A verdict
    string missing from it renders as a bare label with no gloss."""
    assert "NO VERDICT" in VERDICTS
    assert len(VERDICTS) == 9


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


def test_a_measured_row_that_is_not_drug_like_names_its_disqualifier(compound):
    """This branch's shape line was keyed on nothing at all: it said "drug-like
    shape" of every row that reached it, whatever the row's criteria said.

    Three committed rows shipped that sentence under a verdict this build does
    not call drug-like -- CNP0280265.1 (QED 0.1, 3 Lipinski violations),
    CNP0329233.2 (QED 0.14, 3) and CNP0150344.1 (QED 0.11, 3) -- and `because`
    renders on the plant page and the compound page both. It is the defect
    `_drug_likeness_because` was written for, fixed on the no-potency branch and
    left standing here, so both branches now read one predicate through the one
    helper.
    """
    v = verdict(compound(qed=0.1, viol=3), {})
    assert v["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"
    assert not any("drug-like shape" in b for b in v["because"])
    assert v["because"][-1] == "not drug-like: 3 Lipinski violations; QED 0.1 is low"


def test_a_measured_row_failing_on_qed_alone_says_so(compound):
    """The other way a row reaches this branch not drug-like: QED below 0.5 with
    nothing else against it. The third criterion, PAINS, cannot arrive here --
    a PAINS row that is `strong` is taken by the artifact branch above -- so these
    two cases are the whole of what the QED-only line was getting wrong."""
    v = verdict(compound(qed=0.2, viol=0), {})
    assert v["verdict"] == "MEASURED ACTIVITY, NOT A DRUG"
    assert v["because"][-1] == "QED 0.2 is low; shape is not promising either"


def test_a_drug_like_measured_row_still_says_drug_like_shape(compound):
    """The 27 committed rows that pass the predicate keep the sentence they have:
    this fix narrows the claim, it does not withdraw it."""
    v = verdict(compound(qed=0.5, viol=0), {})
    assert v["because"][-1] == "drug-like shape: QED 0.5, 0 Lipinski violations"


def test_pains_demotes_measured_activity_to_artifact(compound):
    c = compound(pains=["catechol_A(92)"], proteins_at_1uM_or_better=8)
    v = verdict(c, {})
    assert v["verdict"] == "PROBABLY AN ASSAY ARTIFACT"
    assert "PAINS substructure (catechol_A(92))" in v["because"][0]


def test_pains_without_potency_values_is_not_an_artifact(compound):
    """The artifact test only fires when something was quantified."""
    c = compound(pains=["catechol_A(92)"], proteins_tested=1, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[])
    # A PAINS match with nothing quantified is NOT DRUG-LIKE, never an artifact.
    assert verdict(c, {})["verdict"] == NOT_DRUG_LIKE


def test_approved_drug_outranks_the_artifact_heuristic(compound):
    """An approved drug is never called a probable artifact.

    This test asserted the opposite until the foxglove run showed what that
    meant: deslanoside (CNP0116456.1), an exact ChEMBL match at max_phase 4.0
    and a cardiac glycoside in clinical use, shipped reading "Probable assay
    artifact" because its only two potency values are screening readouts.

    The heuristic is for compounds that LOOK active and are not. A structure
    ChEMBL holds at phase 4 is a drug whatever its measured profile looks like,
    so approval decides the verdict -- and the signal is kept, as a caveat that
    says which of the two claims it qualifies.
    """
    c = compound(pains=["quinone_A(370)"], max_phase=4.0, forms=[MORPHINE_FORM])
    v = verdict(c, {})
    assert v["verdict"] == "APPROVED DRUG"
    demoted = [x for x in v["caveats"] if "PAINS substructure (quinone_A(370))" in x]
    assert len(demoted) == 1
    # It qualifies the evidence, not the approval, and says so in those words.
    assert demoted[0].startswith("this qualifies the measured evidence below and not the "
                                 "approval: ")
    # And the headline is still the approval and nothing else: drug-likeness,
    # measured activity and this caveat are three claims, never one sentence.
    assert "artifact" not in v["headline"] and "PAINS" not in v["headline"]


def test_an_approved_drug_with_nothing_quantified_gains_no_artifact_caveat(compound):
    """The caveat is gated on the same predicate the artifact verdict was.

    A PAINS substructure says a *measurement* may be an artifact. Where nothing
    was quantified there is no measurement for it to qualify, so the caveat
    would be a sentence about nothing. This is also what keeps poppy still: all
    ten of its approved compounds have an empty artifact list.
    """
    c = compound(pains=["quinone_A(370)"], max_phase=4.0, forms=[MORPHINE_FORM],
                 proteins_tested=1, proteins_with_potency=0, proteins_at_1uM_or_better=0,
                 best=[])
    v = verdict(c, {})
    assert v["verdict"] == "APPROVED DRUG"
    assert not [x for x in v["caveats"] if "qualifies the measured evidence" in x]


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


def test_a_compound_nothing_measured_as_active_is_not_an_assay_artifact(compound):
    """The artifact heuristic needs an apparent positive to explain away.

    Task 11's collision analysis: 16 committed rows -- 9 foxglove, 7 poppy --
    read "Probable assay artifact" while `at_1uM_or_better` was 0. The whole
    measured record of Leucosceptoside A (CNP0176064.2) is one 4.72 IC50 against
    Protein kinase C alpha, around 19 uM. Nothing about it ever looked active,
    so there was no apparent positive for the heuristic to be about -- and the
    label simultaneously denied the row the claim it had earned, that it was
    tested and was not active. "no data", "no activity" and "an outage" are
    three distinct claims here, and these rows were refused the middle one.

    So the gate is `strong`, not `measured`. A PAINS substructure over a weak
    real value is a caveat, not a verdict.
    """
    c = compound(pains=["catechol_A(92)"], proteins_with_potency=1,
                 proteins_at_1uM_or_better=0,
                 best=[{"pchembl": 4.72, "type": "IC50", "target": "Protein kinase C alpha type",
                        "organism": "Homo sapiens", "target_chembl_id": "CHEMBL299",
                        "uniprot": ["P17252"], "form": "CHEMBL1"}])
    v = verdict(c, {})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    # The claim it earned, in the headline, which is where a reader looks first.
    assert "Measured and not active" in v["headline"]
    assert "a negative result, not missing data" in v["headline"]
    assert "artifact" not in v["headline"] and "PAINS" not in v["headline"]
    assert v["because"][-1] == "potency values exist but none reaches 1 uM"


def test_the_demoted_artifact_signal_is_kept_and_says_it_is_not_applied(compound):
    """Demoted, not discarded -- and it must not imply the compound looked active.

    The caveat states in its own words that the signal is recorded and NOT
    applied, and why: nothing reached 1 uM, so there is no positive result for it
    to account for. It renders beside the verdict, in `caveats`, which the page
    and the CLI both print next to the headline.
    """
    c = compound(screening_only=True, proteins_with_potency=1, proteins_at_1uM_or_better=0)
    v = verdict(c, {})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    demoted = [x for x in v["caveats"] if "screening readout" in x]
    assert len(demoted) == 1
    assert demoted[0].startswith("recorded, not applied; nothing here reached 1 uM, so there "
                                 "is no positive result for it to account for: ")
    # Not one word of it asserts activity, apparent or otherwise.
    assert "looked active" not in demoted[0]
    assert "no positive result for it to account for" in demoted[0]


def test_the_demoted_pains_caveat_does_not_read_as_a_contradiction(compound):
    """The whole sentence, not the lead clause alone.

    The lead used to end "there is no apparent activity for it to explain away"
    and the PAINS reason ends "known to produce apparent activity in many
    unrelated assays", so one sentence used "apparent activity" to mean this
    compound and to mean the substructure class, and read as a contradiction.
    The two claims are compatible -- the class does that in general, and here
    there is no positive for it to be about -- so the lead says that instead.
    """
    c = compound(pains=["catechol_A(92)"], proteins_with_potency=1,
                 proteins_at_1uM_or_better=0)
    sentence = next(x for x in verdict(c, {})["caveats"] if x.startswith("recorded, not applied;"))
    assert "known to produce apparent activity in many unrelated assays" in sentence
    # The phrase appears once, in the reason, describing the class -- never in the
    # lead clause describing this compound.
    assert sentence.count("apparent activity") == 1
    lead = sentence.split(": ", 1)[0]
    assert "apparent activity" not in lead and "explain away" not in lead


def test_every_artifact_reason_survives_the_demotion(compound):
    """All of them, not just the first: the verdict used to quote `artifact`
    whole into `because`, so a demotion that kept only tails[0] would lose a
    reason the reader was previously told."""
    c = compound(pains=["catechol_A(92)"], screening_only=True, proteins_with_potency=2,
                 proteins_at_1uM_or_better=0)
    v = verdict(c, {})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    demoted = [x for x in v["caveats"] if "recorded, not applied;" in x]
    assert len(demoted) == 2
    assert any("PAINS substructure (catechol_A(92))" in x for x in demoted)
    assert any("screening readout" in x for x in demoted)


def test_a_weak_row_without_an_artifact_signal_gains_no_caveat(compound):
    """The demotion is gated on `artifact`, so it reaches only rows that would
    have carried the artifact verdict. The 25 poppy rows already reading
    MEASURED, NOT ACTIVE must not gain a sentence."""
    v = verdict(compound(proteins_with_potency=2, proteins_at_1uM_or_better=0), {})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    assert not [x for x in v["caveats"] if "recorded, not applied;" in x]


def test_one_protein_at_1uM_still_reaches_the_artifact_verdict(compound):
    """The gate is `> 0`, not a new threshold. A single potent reading is an
    apparent positive, which is exactly what the heuristic is for, so the 25
    rows that kept the verdict keep it."""
    c = compound(pains=["catechol_A(92)"], proteins_at_1uM_or_better=1)
    v = verdict(c, {})
    assert v["verdict"] == "PROBABLY AN ASSAY ARTIFACT"
    assert not [x for x in v["caveats"] if "recorded, not applied;" in x]


def test_the_demoted_row_still_carries_its_family_mark(compound):
    """A compound whose family contains an approved drug stays marked, whichever
    branch it lands in. Of the 16, CNP0236036.3 is the one in a drug family
    (noscapine); it must not arrive unmarked, and the mark comes from the same
    _family_drug source as the verdict it left."""
    c = compound(identifier="CNP0236036.3", screening_only=True, proteins_with_potency=1,
                 proteins_at_1uM_or_better=0)
    v = verdict(c, {"CNP0236036": "noscapine (CHEMBL364713)"})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    # The literal mark, not a softened restatement of it: the Task 12 review
    # ruled the hedged wording this branch used to emit a regression, because
    # "NOT a new lead" is the categorical conclusion and "may be a less active
    # relative" is not.
    assert any(x.startswith("NOT a new lead: skeleton family CNP0236036 already contains an "
                            "approved drug (noscapine (CHEMBL364713)),") for x in v["caveats"])
    # The weaker reading sits after it, not instead of it.
    assert any("may be a less active relative of noscapine (CHEMBL364713)" in x
               for x in v["caveats"])
    # And the demoted artifact signal is beside both, not instead of either.
    assert any("recorded, not applied;" in x for x in v["caveats"])
    # Nothing in the three sentences says this compound looked active.
    assert "looked active" not in " ".join(v["caveats"])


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
    """The mark first, in the words every other verdict uses, then the reading
    that is specific to a negative result.

    This branch used to word the mark for itself -- "may be a less active
    relative" -- and that was the only place "NOT a new lead" was missing. The
    hedged sentence dropped the categorical conclusion a reader needs, that this
    is not a fresh discovery, so it is now the second caveat and not the mark.
    """
    c = compound(identifier="CNP0144618.9", proteins_at_1uM_or_better=0)
    v = verdict(c, {"CNP0144618": "morphine (CHEMBL70)"})
    assert v["verdict"] == "MEASURED, NOT ACTIVE"
    # The literal mark, character for character as every other branch emits it.
    assert v["caveats"][0] == ("NOT a new lead: skeleton family CNP0144618 already contains an "
                              "approved drug (morphine (CHEMBL70)), so this is a relative of a "
                              "developed compound, not an untouched one")
    # And the weaker reading after it, naming the negative result it rests on, so
    # it cannot be read as the compound having looked active.
    assert v["caveats"][1] == ("nothing measured here reached 1 uM, so it may be a less active "
                              "relative of morphine (CHEMBL70)")


def test_the_family_mark_is_one_string_on_every_verdict_that_carries_it(compound):
    """The invariant the comment at the top of verdict() states: a compound whose
    skeleton family contains an approved drug is marked in the SAME WORDS and the
    same field, so the mark cannot be stated on one verdict and softened on
    another. MEASURED, NOT ACTIVE was the one branch where that was false.

    Not a loop over `VERDICTS`: each verdict is reached by the evidence shape
    that produces it, so a branch cannot pass by never being visited.
    """
    skeletons = {"CNP0144618": "morphine (CHEMBL70)"}
    mark = ("NOT a new lead: skeleton family CNP0144618 already contains an approved drug "
            "(morphine (CHEMBL70)), so this is a relative of a developed compound, not an "
            "untouched one")
    shapes = {
        # measured, nothing at 1 uM -> MEASURED, NOT ACTIVE
        "MEASURED, NOT ACTIVE": {"proteins_at_1uM_or_better": 0},
        # measured and potent, exact match -> MEASURED ACTIVITY, NOT A DRUG
        "MEASURED ACTIVITY, NOT A DRUG": {"proteins_at_1uM_or_better": 2},
        # potent with a PAINS substructure -> PROBABLY AN ASSAY ARTIFACT
        "PROBABLY AN ASSAY ARTIFACT": {"pains": ["catechol_A(92)"],
                                       "proteins_at_1uM_or_better": 2},
        # potent, connectivity class only -> SKELETON HAS MEASURED ACTIVITY
        "SKELETON HAS MEASURED ACTIVITY": {"match": "connectivity class",
                                           "proteins_at_1uM_or_better": 2,
                                           "forms": CONNECTIVITY_FORMS},
    }
    for expected, over in shapes.items():
        v = verdict(compound(identifier="CNP0144618.9", **over), skeletons)
        assert v["verdict"] == expected, over
        assert mark in v["caveats"], (expected, v["caveats"])


def test_tested_without_a_potency_value_is_not_called_measured(compound):
    c = compound(proteins_tested=1, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, best=[])
    v = verdict(c, {})
    assert v["verdict"] == DRUG_LIKE  # default fixture: QED 0.7, no violations, no PAINS
    assert "not one record carries a potency value" in " ".join(v["because"])


def test_no_chembl_record_is_a_no_potency_row_split_by_drug_likeness(compound):
    c = compound(match="not in ChEMBL", state="no ChEMBL record", best=[])
    v = verdict(c, {})
    assert v["verdict"] == DRUG_LIKE  # default fixture: QED 0.7, no violations, no PAINS
    assert v["because"][0] == "no ChEMBL record"


def test_a_no_potency_row_with_a_lipinski_violation_is_not_drug_like(compound):
    c = compound(state="no ChEMBL record", qed=0.5, viol=1, best=[])
    v = verdict(c, {})
    assert v["verdict"] == NOT_DRUG_LIKE  # QED 0.5 but one Lipinski violation
    # "1 Lipinski violations" until the agreement helper; the count and its noun
    # agree now, here as everywhere a number meets a word.
    assert v["because"][1] == "not drug-like: 1 Lipinski violation"
    # UPDATED in Task 5 fix round 2. This pinned one caveat for every kind of
    # nothing, including a compound that WAS tested and whose record simply
    # carries no number -- "nobody has looked" is false there, and it was being
    # printed beside a headline saying the opposite. It is asserted here as the
    # absent-from-ChEMBL case, which is the one case the old wording was right
    # about; the distinction itself is pinned by the two tests below, so this
    # cannot collapse back into a single string.
    assert v["caveats"] == ["absence of data, not absence of effect: nobody has looked"]
    tested = verdict(compound(proteins_tested=2, proteins_with_potency=0,
                              proteins_at_1uM_or_better=0, best=[]), {})
    # `v` has a Lipinski violation (NOT DRUG-LIKE); `tested` is the default drug-like
    # fixture. Both are no-potency rows whichever side of the split they land on.
    assert tested["verdict"] == DRUG_LIKE
    assert v["verdict"] in NO_POTENCY
    assert tested["caveats"] != v["caveats"]
    assert "nobody has looked" not in tested["caveats"][0]


def test_a_no_potency_row_notes_low_qed_as_its_disqualifier(compound):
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
    assert verdict(c, {"CNP0144618": "morphine (CHEMBL70)"})["verdict"] == DRUG_LIKE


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


def test_the_no_verdict_sentence_names_the_database_that_failed(compound):
    """Nine foxglove rows said ChEMBL was down. UniChem was down; ChEMBL answered
    every call it was given. An outage reported against the wrong service is a
    false provenance claim, and provenance is most of what this tool offers."""
    c = compound(state=present.outage_state("UniChem"))
    v = verdict(c, {})
    assert v["verdict"] == "NO VERDICT"
    assert "UniChem did not answer for this compound" in v["headline"]
    assert v["because"] == ["UniChem did not answer for this compound"]
    # Not one mention of a database that answered.
    assert "ChEMBL" not in v["headline"] and "ChEMBL" not in " ".join(v["because"])
    # The outage claim itself is unchanged.
    assert "an outage, not a finding" in v["headline"]
    assert v["caveats"] == ["this is an outage, not a finding"]


def test_a_chembl_outage_still_names_chembl(compound):
    v = verdict(compound(state=present.outage_state("ChEMBL")), {})
    assert "ChEMBL did not answer for this compound" in v["headline"]


def test_poppy_verdicts_rederive_from_stored_evidence(poppy):
    """Real data, real call: verdict() recomputed from each stored compound must
    equal the verdict stored beside it. Not a read of the stored value.

    The whole dict, field for field: `verdict`, `because`, `caveats` and
    `headline`. This is the only check that a *committed* headline and a
    *committed* caveat list are the ones verdict() computes -- every other
    headline test runs on synthetic input. Never narrow it: a narrowed
    comparison would let the published file drift from the code that explains it.
    """
    compounds = [c for c in poppy["compounds"] if isinstance(c.get("verdict"), dict)]
    assert len(compounds) == 259
    seen = set()
    for c in compounds:
        got = verdict(c, poppy["drug_skeletons"])
        assert got == c["verdict"], c["identifier"]
        assert got["headline"].endswith("."), c["identifier"]
        seen.add(got["verdict"])
    # NO VERDICT is absent on purpose: every database answered during the committed
    # run, and that verdict exists only for the run where one does not.
    assert seen == set(VERDICTS) - {"NO VERDICT"}


def test_foxglove_verdicts_rederive_from_stored_evidence(foxglove):
    """The same guard, on the plant nothing was tuned against.

    The poppy test above was the only committed-verdict check in the suite, so
    nothing would have caught foxglove's published verdicts drifting from the
    code that explains them -- and nothing would have caught a regression of the
    branch order that published deslanoside, a drug in clinical use, as a
    probable assay artifact. Poppy cannot catch that one: all ten of its
    approved compounds have an empty artifact list, so not one of its rows
    reaches the branch that was wrong.

    Whole dict, field for field, for the same reason as poppy's: a narrowed
    comparison would let the published file drift from the code behind it.
    """
    compounds = [c for c in foxglove["compounds"] if isinstance(c.get("verdict"), dict)]
    assert len(compounds) == 179
    seen = set()
    for c in compounds:
        got = verdict(c, foxglove["drug_skeletons"])
        assert got == c["verdict"], c["identifier"]
        assert got["headline"].endswith("."), c["identifier"]
        seen.add(got["verdict"])
    # Foxglove's own set, which is not poppy's: no MEASURED, NOT ACTIVE is
    # absent but NO VERDICT is, because the re-run found every database up.
    assert "NO VERDICT" not in seen
    assert "APPROVED DRUG" in seen and "SKELETON HAS MEASURED ACTIVITY" in seen


def test_foxglove_s_approved_drugs_are_published_as_approved_drugs(foxglove):
    """The precedence fix's own output, pinned in the committed file.

    All four of this plant's exact phase-4 structures, deslanoside included --
    it is the one row of 438 across both plants whose verdict the fix changed,
    so it is the row that proves the fix is still in place.
    """
    approved = [c for c in foxglove["compounds"]
                if c.get("chembl", {}).get("match") == "exact"
                and (c.get("activity", {}).get("max_phase") or 0) >= 4]
    assert sorted(c["identifier"] for c in approved) == [
        "CNP0116456.1", "CNP0166169.1", "CNP0232000.1", "CNP0350835.1"]
    assert [c["verdict"]["verdict"] for c in approved] == ["APPROVED DRUG"] * 4

    deslanoside = find(foxglove, "CNP0116456.1")["verdict"]
    assert "artifact" not in deslanoside["headline"]
    # The signal that used to be its verdict is still reported, as a caveat that
    # says which of the two claims it qualifies.
    assert [x for x in deslanoside["caveats"]
            if x.startswith("this qualifies the measured evidence below and not the approval: ")
            and "screening readout" in x]


def test_poppy_named_compounds(poppy):
    by_id = {c["identifier"]: c for c in poppy["compounds"]}
    ds = poppy["drug_skeletons"]
    assert verdict(by_id["CNP0144618.2"], ds)["verdict"] == "APPROVED DRUG"
    assert verdict(by_id["CNP0144618.5"], ds)["verdict"] == "SKELETON HAS MEASURED ACTIVITY"
    # papaverine: exact match, but max_phase is 3.0, so not the top tier. A number,
    # not the string ChEMBL sends: _form_stats coerces it at the boundary, and the
    # committed file has carried numbers since Task 6 regenerated it.
    phase = by_id["CNP0102713.0"]["activity"]["max_phase"]
    assert phase == 3.0 and isinstance(phase, float)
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
    (DRUG_LIKE, {"match": "not in ChEMBL", "state": "no ChEMBL record"}, {}),
    (NOT_DRUG_LIKE, {"match": "not in ChEMBL", "state": "no ChEMBL record", "qed": 0.3}, {}),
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
    no_data, no_activity = got[DRUG_LIKE], got["MEASURED, NOT ACTIVE"]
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
    for h in _headlines(compound).values():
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


def test_tested_without_a_number_is_not_called_no_data(compound):
    """Review I2. 33 of poppy's 161 NOTHING MEASURED compounds were tested against
    single proteins; no record carried a potency value. "No data" is a claim about
    what exists, and it contradicted the sentence's own second half."""
    c = compound(proteins_tested=2, proteins_with_potency=0, proteins_at_1uM_or_better=0,
                 best=[])
    v = verdict(c, {})
    assert v["verdict"] == DRUG_LIKE
    assert v["headline"] == ("Tested, with no number reported \u2014 2 single-protein targets "
                            "tested and not one record carries a potency value.")
    assert "No data" not in v["headline"]


def test_never_looked_at_still_says_no_data(compound):
    """The other half of I2: when the structure is not in ChEMBL at all, "no data"
    is the accurate claim and must stay."""
    h = verdict(compound(match="not in ChEMBL", state="no ChEMBL record"), {})["headline"]
    assert h.startswith("No data, which is not the same as no activity \u2014")


@pytest.mark.parametrize("state", list(NO_DATA_SENTENCES))
def test_each_kind_of_nothing_gets_the_lead_that_fits_it(compound, state):
    lead, _caveat = NO_DATA_SENTENCES[state]
    c = compound(state=state, proteins_tested=2, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, records_all=3, best=[])
    assert verdict(c, {})["headline"].startswith(lead + " \u2014 ")


def test_no_poppy_compound_that_was_tested_is_told_it_has_no_data(poppy):
    """Over the real file, per state: the 96 compounds ChEMBL holds nothing for
    lead with "No data"; the 65 it holds something for do not. Counts asserted so
    a regression moves a number instead of hiding."""
    ds = poppy["drug_skeletons"]
    seen = collections.Counter()
    for c in poppy["compounds"]:
        if not isinstance(c.get("verdict"), dict):
            continue
        v = verdict(c, ds)
        if v["verdict"] not in NO_POTENCY:
            continue
        state = c["activity"]["state"]
        lead, caveat = NO_DATA_SENTENCES[state]
        assert v["headline"].startswith(lead + " \u2014 "), c["identifier"]
        assert v["caveats"][-1] == caveat, c["identifier"]
        seen[state] += 1
    assert dict(seen) == {"no ChEMBL record": 93, "measured": 33,
                          "records exist, none on a single protein": 32,
                          "in ChEMBL, nothing measured": 3}
    assert sum(seen.values()) == 161
    says_no_data = seen["no ChEMBL record"] + seen["in ChEMBL, nothing measured"]
    assert (says_no_data, 161 - says_no_data) == (96, 65)


def test_the_caveat_agrees_with_the_headline_beside_it(compound):
    """Fix round 2. The caveat is rendered next to the headline, so "nobody has
    looked" beside "2 single-protein targets tested" is two adjacent fields
    asserting opposite things. Each kind of nothing gets its own caveat, and every
    one of them still refuses the "no activity" inference."""
    c = compound(proteins_tested=2, proteins_with_potency=0, proteins_at_1uM_or_better=0,
                 best=[])
    v = verdict(c, {})
    assert v["verdict"] == DRUG_LIKE
    assert v["caveats"] == ["a missing number is not absence of effect: somebody looked, "
                            "and no record reports a potency value"]
    assert "2 single-protein targets tested" in v["headline"]
    assert "not absence of effect" in v["caveats"][0]  # the inference is still refused


@pytest.mark.parametrize("state", list(NO_DATA_SENTENCES))
def test_each_kind_of_nothing_gets_the_caveat_that_fits_it(compound, state):
    _lead, caveat = NO_DATA_SENTENCES[state]
    c = compound(state=state, proteins_tested=2, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, records_all=3, best=[])
    v = verdict(c, {})
    assert v["caveats"] == [caveat]
    assert "absence of effect" in caveat  # four wordings, one refused inference


def test_the_four_caveats_are_four_distinct_strings(compound):
    """So this cannot regress into one string again."""
    seen = set()
    for state in NO_DATA_SENTENCES:
        c = compound(state=state, proteins_tested=2, proteins_with_potency=0,
                     proteins_at_1uM_or_better=0, records_all=3, best=[])
        seen.add(verdict(c, {})["caveats"][-1])
    assert len(seen) == len(NO_DATA_SENTENCES) == 4


# ------------------------------------------- the lead and the caveat as one pair
# Fix round 3. The lead and the caveat used to branch over `state` independently,
# so nothing made them agree and three review rounds each found one more surface
# of the same disagreement. They come from one lookup now, and these tests pin the
# property rather than the strings: a fifth state, or an edited pair, fails here.
LEAD_SAYS_NOBODY_LOOKED = "No data"
CAVEAT_SAYS_NOBODY_LOOKED = ("nobody has looked", "nobody has assayed")
CAVEAT_SAYS_SOMEBODY_LOOKED = ("somebody looked", "the records ChEMBL holds")


def test_the_classification_covers_every_no_data_state_and_nothing_else():
    """The four states measured_activity() can return with nothing quantified. A
    new one must declare its pair here rather than inherit a default."""
    assert set(NO_DATA_SENTENCES) == {
        "measured", "no ChEMBL record", "in ChEMBL, nothing measured",
        "records exist, none on a single protein"}


@pytest.mark.parametrize("state", list(NO_DATA_SENTENCES))
def test_the_lead_and_its_caveat_cannot_disagree(state):
    """The property, for every state in the classification: a lead claiming "no
    data" may only be paired with a caveat saying nobody looked, and a lead
    claiming something was done may only be paired with a caveat saying somebody
    did. Either half edited alone fails."""
    lead, caveat = NO_DATA_SENTENCES[state]
    lead_claims_absence = lead.startswith(LEAD_SAYS_NOBODY_LOOKED)
    caveat_claims_absence = any(s in caveat for s in CAVEAT_SAYS_NOBODY_LOOKED)
    caveat_claims_activity = any(s in caveat for s in CAVEAT_SAYS_SOMEBODY_LOOKED)
    # Exactly one of the two claims, and the caveat makes the same one as the lead.
    assert caveat_claims_absence != caveat_claims_activity, (state, caveat)
    assert lead_claims_absence == caveat_claims_absence, (state, lead, caveat)
    assert lead.startswith("Tested") != lead_claims_absence, (state, lead)
    assert "absence of effect" in caveat, state  # the refused inference, always


@pytest.mark.parametrize("state", list(NO_DATA_SENTENCES))
def test_verdict_emits_the_declared_pair_for_every_state(compound, state):
    """The pairing is not just declared, it is what reaches the verdict dict."""
    lead, caveat = NO_DATA_SENTENCES[state]
    c = compound(state=state, proteins_tested=2, proteins_with_potency=0,
                 proteins_at_1uM_or_better=0, records_all=3, best=[])
    v = verdict(c, {})
    assert v["verdict"] == DRUG_LIKE
    assert v["headline"].startswith(lead + " \u2014 ")
    assert v["caveats"][-1] == caveat


def test_an_unclassified_state_raises_instead_of_inventing_a_sentence(compound):
    """No assertive fallthrough: a state nobody has classified must stop the chain,
    not get a plausible English sentence about data we cannot describe."""
    c = compound(state="ChEMBL answered with something new", proteins_tested=0,
                 proteins_with_potency=0, proteins_at_1uM_or_better=0, best=[])
    with pytest.raises(KeyError, match="NO_DATA_SENTENCES"):
        verdict(c, {})
    with pytest.raises(KeyError, match="NO_DATA_SENTENCES"):
        _no_data_sentences({"state": "something else entirely"})


def test_no_poppy_compound_with_records_is_told_nobody_has_looked(poppy):
    """The real split, the same way the lead clause is checked: only the 93
    NOTHING MEASURED compounds genuinely absent from ChEMBL keep "nobody has
    looked". The other 68 have records of some kind (33 tested with no number, 32
    with no single-protein record, 3 registered but never assayed)."""
    ds = poppy["drug_skeletons"]
    looked = absent = 0
    for c in poppy["compounds"]:
        if not isinstance(c.get("verdict"), dict):
            continue
        v = verdict(c, ds)
        if v["verdict"] not in NO_POTENCY:
            continue
        caveat = v["caveats"][-1]
        if c["activity"]["state"] == "no ChEMBL record":
            assert caveat == "absence of data, not absence of effect: nobody has looked"
            absent += 1
        else:
            assert "nobody has looked" not in caveat, c["identifier"]
            assert "absence of effect" in caveat, c["identifier"]
            looked += 1
    assert (absent, looked) == (93, 68)


def test_the_precursor_lead_makes_no_claim_that_could_contradict_its_evidence(poppy):
    """The structural fix applied to the other verdict that quotes `phrase`: its
    lead names the family, which is what distinguishes it, and says nothing about
    what was measured -- so it cannot disagree with the clause after the dash the
    way the previous "Nothing measured on it" lead did on the 2 of poppy's 5
    precursors that ARE in the `measured` state. Each state's own numbers still
    follow the dash."""
    ds = poppy["drug_skeletons"]
    seen = collections.Counter()
    for c in poppy["compounds"]:
        if not isinstance(c.get("verdict"), dict):
            continue
        v = verdict(c, ds)
        if v["verdict"] != "PRECURSOR TO A KNOWN DRUG":
            continue
        state = c["activity"]["state"]
        seen[state] += 1
        assert v["headline"].startswith("In the skeleton family of an approved drug \u2014 ")
        for claim in ("No data", "Nothing measured", "Tested"):
            assert not v["headline"].startswith(claim), c["identifier"]
        assert _no_data_phrase(c["activity"]) in v["headline"], c["identifier"]
    assert dict(seen) == {"measured": 2, "records exist, none on a single protein": 2,
                          "no ChEMBL record": 1}


def test_a_drug_family_is_marked_even_when_the_skeleton_evidence_is_strong(compound):
    """Review I1. The mark is unconditional: this tool exists to find compounds
    that are not drugs yet, so strong evidence does not excuse dropping it."""
    c = compound(identifier="CNP0144618.5", match="connectivity class",
                 evidence_level="skeleton", forms=CONNECTIVITY_FORMS)
    v = verdict(c, MORPHINE_FAMILY)
    assert v["verdict"] == "SKELETON HAS MEASURED ACTIVITY"
    assert any("NOT a new lead" in x and "morphine (CHEMBL70)" in x for x in v["caveats"])


def test_a_drug_family_is_marked_on_a_probable_artifact(compound):
    c = compound(identifier="CNP0144618.7", screening_only=True)
    v = verdict(c, MORPHINE_FAMILY)
    assert v["verdict"] == "PROBABLY AN ASSAY ARTIFACT"
    assert any("NOT a new lead" in x and "morphine (CHEMBL70)" in x for x in v["caveats"])


def test_the_family_mark_is_the_same_sentence_wherever_it_appears(compound):
    """One wording, so a reader who has learned it on one verdict recognises it on
    the next, and so no verdict can carry a weaker version of it."""
    marks = set()
    for kwargs in [{}, {"screening_only": True},
                   {"match": "connectivity class", "evidence_level": "skeleton",
                    "forms": CONNECTIVITY_FORMS}]:
        v = verdict(compound(identifier="CNP0144618.1", **kwargs), MORPHINE_FAMILY)
        marks |= {x for x in v["caveats"] if "NOT a new lead" in x}
    assert len(marks) == 1


def _approved_forms(c):
    """The compound's own ChEMBL forms at phase >= 4, read straight off the record.

    Deliberately not _approved_drug_in_own_class: this is the independent witness
    the tests below judge that function's output against.
    """
    return [f for f in c["activity"].get("forms") or []
            if f.get("max_phase") is not None and float(f["max_phase"]) >= 4]


def test_a_compound_whose_own_record_shows_an_approved_drug_is_marked(poppy):
    """Review C1, and the population is derived WITHOUT drug_skeletons.

    The old version of this file enumerated families via `ds.get(...)` + `continue`,
    so a family the builder never registered was skipped rather than failed, and
    the suite validated the family mark against the same source it was testing.
    This asks the compounds' own records instead: whoever stores an approved form
    at phase >= 4 is a relative of an approved drug, whatever drug_skeletons knows.

    The real case: CNP0079857.4 / .3 (buprenorphine) store
    `class_contains_approved_drug: true` and an approved BUPRENORPHINE form, yet
    CNP0079857 is absent from drug_skeletons because its only exact member
    (CNP0079857.5) has max_phase None. Before the fix these two shipped
    SKELETON HAS MEASURED ACTIVITY at pChEMBL 10.4 with no mark at all.
    """
    ds = poppy["drug_skeletons"]
    marked, is_the_drug, population = 0, 0, 0
    for c in poppy["compounds"]:
        if not isinstance(c.get("verdict"), dict):
            continue
        forms = _approved_forms(c)
        agg = c["activity"].get("aggregates") or {}
        # The flag and the forms are the same fact by construction; disagreement
        # would mean the aggregates do not describe the record they sit on.
        assert bool(forms) == bool(agg.get("class_contains_approved_drug")), c["identifier"]
        if not forms:
            continue
        population += 1
        v = verdict(c, ds)
        if v["verdict"] == "APPROVED DRUG":
            is_the_drug += 1   # this IS the drug; the family is named for it
            continue
        mark = [x for x in v["caveats"] if "NOT a new lead" in x]
        assert mark, (c["identifier"], v["verdict"], "no NOT-a-new-lead caveat")
        # and it must name a real drug, not an empty parenthesis
        named = ds.get(c["identifier"].split(".")[0])
        assert named or any(f["chembl_id"] in mark[0] for f in forms), c["identifier"]
        marked += 1
    assert (population, marked, is_the_drug) == (20, 10, 10)


def test_the_buprenorphine_family_is_marked_without_being_in_drug_skeletons(poppy):
    """C1 pinned to the exact records, so a regression names itself."""
    ds = poppy["drug_skeletons"]
    by_id = {c["identifier"]: c for c in poppy["compounds"]}
    assert "CNP0079857" not in ds                                   # still not registered
    assert by_id["CNP0079857.5"]["activity"]["max_phase"] is None   # which is why
    for ident, drug in [("CNP0079857.4", "CHEMBL511142"),
                        ("CNP0079857.3", "CHEMBL2368861")]:
        v = verdict(by_id[ident], ds)
        assert v["verdict"] == "SKELETON HAS MEASURED ACTIVITY", ident
        mark = [x for x in v["caveats"] if "NOT a new lead" in x]
        assert len(mark) == 1, ident
        assert drug in mark[0] and "BUPRENORPHINE" in mark[0], (ident, mark)


def test_every_poppy_compound_in_a_drug_family_carries_the_mark(poppy):
    """Review I1: the population is the UNION of both witnesses, and no branch
    skips a compound silently.

      skeleton in drug_skeletons            32  (COCONUT prefixes, exact members only)
      own class contains an approved drug   20  (the compound's own ChEMBL forms)
      both                                  18
      union                                 34  = 10 that ARE the drug + 24 relatives

    Was (22, 10) when the population came from drug_skeletons alone. The 24 is the
    number that moved, and it moved because two compounds stopped being skipped.
    """
    ds = poppy["drug_skeletons"]
    marked, is_the_drug, by_source = 0, 0, collections.Counter()
    for c in poppy["compounds"]:
        if not isinstance(c.get("verdict"), dict):
            continue
        family = ds.get(c["identifier"].split(".")[0])
        forms = _approved_forms(c)
        if family:
            by_source["drug_skeletons"] += 1
        if forms:
            by_source["own class"] += 1
        if not (family or forms):
            continue
        by_source["union"] += 1
        v = verdict(c, ds)
        if v["verdict"] == "APPROVED DRUG":
            is_the_drug += 1
            continue
        # Named from whichever witness exists, checked against the raw record: the
        # drug_skeletons label, or the ChEMBL id of an approved form of its own.
        #
        # `because` is excluded on purpose. A connectivity-class verdict dumps a
        # "per form:" line there listing every ChEMBL id in the class, including
        # the approved one, so searching it would let this test pass on a compound
        # that names the drug only incidentally and makes no claim about the
        # family at all -- which is exactly how C1 hid. The headline and the
        # caveats are where a reader is told something.
        text = " ".join([v["headline"]] + v["caveats"])
        assert (family and family in text) or any(f["chembl_id"] in text for f in forms), \
            (c["identifier"], v["verdict"])
        # And in the SAME WORDS, not a softened version. This clause is Task 12's:
        # the check above passes on any sentence naming the drug, which is how the
        # MEASURED, NOT ACTIVE branch's "may be a less active relative of it" went
        # unnoticed as a replacement for the mark.
        #
        # PRECURSOR TO A KNOWN DRUG used to be exempted here, on the ground that
        # the family IS its verdict and a caveat would say it twice. That is the
        # ruling the final review reversed (R-W1), and this exemption is why C1
        # hid: 1b29f09 had already settled that a sentence mentioning the family
        # is not the mark, and the same reasoning condemns a headline mentioning
        # it. No verdict is exempt here now; the two that are exempt in the code
        # are APPROVED DRUG and NO VERDICT, and neither reaches this line.
        assert any("NOT a new lead" in x for x in v["caveats"]), \
            (c["identifier"], v["verdict"], v["caveats"])
        marked += 1
    assert (marked, is_the_drug) == (24, 10)
    assert by_source == {"drug_skeletons": 32, "own class": 20, "union": 34}


def test_the_poppy_verdict_tally_matches_the_recomputed_one(poppy):
    """The stored `verdict_tally` must equal the one recomputed from the rows.

    Named `..._is_unmoved` until Task 12, when it moved: the artifact gate sent
    seven rows to MEASURED, NOT ACTIVE (20 -> 13 and 25 -> 32). The name was then
    the opposite of what the test asserts, which is that the committed summary
    agrees with the committed rows -- not that either is frozen. A header that
    disagrees with the table under it is the defect; whether the numbers changed
    between tasks is not this test's business.
    """
    from collections import Counter
    got = Counter(verdict(c, poppy["drug_skeletons"])["verdict"]
                  for c in poppy["compounds"] if isinstance(c.get("verdict"), dict))
    assert dict(got.most_common()) == poppy["verdict_tally"]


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


# --------------------------------------------- the family mark, unconditionally
# What no test on this branch did until the final review, and what C1 was
# invisible to all 357 of them for the want of: assert the honesty rule itself,
# over every row of both committed plants and over every branch of the table,
# rather than over a population that happens to exclude a branch.
#
# The rule, in the README's own words (README.md "Honesty rules"): a compound
# whose skeleton family already contains an approved drug is marked "NOT a new
# lead", even when its own evidence is strong. The exceptions are named in the
# code, as data, and are asserted here rather than assumed.
EXEMPT = {"APPROVED DRUG", "NO VERDICT"}


def test_the_exempt_verdicts_are_exactly_the_two_the_rule_names():
    """A third exemption added to the code must come here and be argued for.

    This is the assertion the previous audit lacked: it closed the gap by
    counting five PRECURSOR headlines as disclosure, which made the exempt set
    an implicit three with nothing stating the third.
    """
    assert MARK_EXEMPT_VERDICTS == EXEMPT
    assert EXEMPT <= set(VERDICTS)
    # And six verdicts are left to carry it, which is what makes the sweeps below
    # cover something.
    assert len(set(VERDICTS) - EXEMPT) == 7


@pytest.mark.parametrize("plant", ["poppy", "foxglove"])
def test_every_committed_row_in_a_drug_family_carries_the_literal_mark(plant, request):
    """Both plants, all 438 rows, every branch, no exemption but the two named.

    `_family_drug` is the union of both witnesses -- the COCONUT skeleton
    prefixes and the compound's own ChEMBL connectivity class -- so a row this
    skips is a row with no family at all. Under the shape that preceded this, all
    8 PRECURSOR rows across both plants failed it, three of them
    (CNP0350835.0/.2/.3) storing `class_contains_approved_drug: true` beside an
    approved ACETYLDIGITOXIN form in their own `activity.forms`.
    """
    result = request.getfixturevalue(plant)
    ds = result["drug_skeletons"]
    rows = [c for c in result["compounds"] if isinstance(c.get("verdict"), dict)]
    assert len(rows) >= 179
    in_a_family, marked, exempt = 0, 0, collections.Counter()
    unmarked = []
    for c in rows:
        if _family_drug(c, ds) is None:
            continue
        in_a_family += 1
        v = verdict(c, ds)
        assert v == c["verdict"], c["identifier"]      # the stored row, not just the code
        if v["verdict"] in EXEMPT:
            exempt[v["verdict"]] += 1
            continue
        if any(x.startswith("NOT a new lead: ") for x in v["caveats"]):
            marked += 1
        else:
            unmarked.append((c["identifier"], v["verdict"]))
    assert unmarked == []
    # Non-vacuity: the population is real, and the exemptions did not swallow it.
    assert in_a_family >= 7 and marked >= 3, (in_a_family, marked, dict(exempt))
    assert in_a_family == marked + sum(exempt.values())
    assert set(exempt) <= EXEMPT


def _in_a_family(compound, **over):
    """One compound whose own ChEMBL class contains an approved drug.

    Buprenorphine's shape exactly (a3c69da): the compound carries no phase of
    its own -- so it cannot reach APPROVED DRUG -- while its connectivity class
    holds a form at phase 4 and its own `aggregates` say so. The own-class
    witness rather than `drug_skeletons`, so the mark cannot come from the
    caller's dict: `_approved_drug_in_own_class` reads the record.
    """
    c = compound(
        max_phase=None,
        forms=[{"chembl_id": "CHEMBL999", "pref_name": "FAKEDRUG", "max_phase": 4.0,
                "first_approval": 1999, "top_pchembl": None}],
        **over)
    c["activity"]["aggregates"]["class_contains_approved_drug"] = True
    return c


# One record per verdict the mark applies to, reaching that branch and carrying a
# family. Written as inputs and not as expectations: the verdict each produces is
# asserted, so a record that stopped reaching its branch fails loudly instead of
# quietly testing a different one.
MARK_BRANCHES = {
    "PROBABLY AN ASSAY ARTIFACT": {"pains": ["catechol_A(92)"]},
    "MEASURED, NOT ACTIVE": {"proteins_at_1uM_or_better": 0, "best": []},
    "MEASURED ACTIVITY, NOT A DRUG": {},
    "SKELETON HAS MEASURED ACTIVITY": {"match": "connectivity class"},
    "PRECURSOR TO A KNOWN DRUG": {"state": "in ChEMBL, nothing measured"},
    DRUG_LIKE: {"state": "in ChEMBL, nothing measured"},
    NOT_DRUG_LIKE: {"state": "in ChEMBL, nothing measured", "pains": ["catechol_A(92)"]},
}


@pytest.mark.parametrize("expected", sorted(MARK_BRANCHES))
def test_every_branch_that_can_carry_the_mark_does_carry_it(compound, expected):
    """The audit as a test: one synthetic row per non-exempt verdict.

    C2 was latent -- zero instances in either committed plant -- so the committed
    sweep above cannot see it, and the next plant run would have shipped it. The
    two branches that had never applied the mark are the last two entries here,
    and both failed this before the fix: NO POTENCY MEASURED with an own-class
    witness returned a headline saying nothing whatever about the family.
    """
    over = dict(MARK_BRANCHES[expected])
    pains = over.pop("pains", ())
    skeletons = ({"CNP0000001": "FAKEDRUG (CHEMBL999)"}
                 if expected == "PRECURSOR TO A KNOWN DRUG" else {})
    c = _in_a_family(compound, pains=pains, **over)
    v = verdict(c, skeletons)
    assert v["verdict"] == expected, (v["verdict"], v["headline"])
    mark = [x for x in v["caveats"] if x.startswith("NOT a new lead: ")]
    assert len(mark) == 1, v["caveats"]
    assert "FAKEDRUG (CHEMBL999)" in mark[0]
    # The same string on every branch, so a row crossing between two verdicts
    # keeps the identical sentence.
    assert mark[0] == ("NOT a new lead: skeleton family CNP0000001 already contains an "
                       "approved drug (FAKEDRUG (CHEMBL999)), so this is a relative of a "
                       "developed compound, not an untouched one")


@pytest.mark.parametrize("expected", sorted(MARK_BRANCHES))
def test_no_branch_invents_a_mark_where_there_is_no_family(compound, expected):
    """The other direction, so the test above cannot pass by marking everything."""
    over = dict(MARK_BRANCHES[expected])
    pains = over.pop("pains", ())
    c = compound(pains=pains, **over)
    v = verdict(c, {})
    assert not [x for x in v["caveats"] if x.startswith("NOT a new lead: ")], v["caveats"]


def test_the_mark_is_applied_after_the_branch_table_and_not_inside_it():
    """Mechanism, not intent: `chosen()` may not assemble its own caveat list.

    C1 was the fourth instance of one root cause -- a `verdict()` return reached
    above the unconditional mark -- and the fix was to leave nothing above it.
    Every return in the branch table carries its own caveats alone, and the
    shared caveats and the mark are prefixed once at the single exit. A branch
    that wrote `caveats + ...` for itself would be back inside the old shape, so
    the source is read: the only `caveats +` in the function is that one exit.

    The exit search WALKS the whole function body. It read `outer.body` -- direct
    children only -- until the re-review, so a `return` placed inside any `if`
    at the top level of `verdict()` was invisible to the one test whose entire
    purpose is "no return bypasses the exit". The reviewer inserted exactly that
    and this test passed. The behavioural sweeps over both plants and over every
    branch did catch it, so the protection held; but a positional test for a
    structural property is the same mistake in miniature as a comment asserting
    a property the code does not have.
    """
    import ast
    import inspect

    import server.chain as chain_module
    source = inspect.getsource(chain_module.verdict)
    tree = ast.parse(source.lstrip())
    outer = tree.body[0]
    inner = [n for n in outer.body if isinstance(n, ast.FunctionDef)]
    assert [n.name for n in inner] == ["chosen"], "the branch table moved or was renamed"
    # Every `return` in `chosen` is a dict literal, and none of its "caveats"
    # values reads the shared list or the mark.
    forbidden = {"caveats", "not_a_new_lead", "mark"}
    returns = [n for n in ast.walk(inner[0]) if isinstance(n, ast.Return)]
    # One per verdict, NO VERDICT included -- except that the two no-potency
    # verdicts share one return, which chooses between them on drug-likeness.
    assert len(returns) == len(VERDICTS) - 1, len(returns)
    for node in returns:
        assert isinstance(node.value, ast.Dict), ast.dump(node)
        keys = [k.value for k in node.value.keys]
        base = ["verdict", "headline", "because", "caveats"]
        # The one return that carries a per-row reason is the no-potency one.
        assert keys in (base, ["verdict", "no_potency_reason", "headline", "because",
                               "caveats"]), keys
        value = node.value.values[keys.index("caveats")]
        names = {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}
        assert not names & forbidden, (keys, sorted(names))
    # And there is exactly ONE return in verdict() outside the branch table,
    # found by walking the entire body rather than listing its direct children,
    # so a return nested in an `if` cannot hide from this.
    inside_chosen = {id(n) for n in ast.walk(inner[0])}
    exits = [n for n in ast.walk(outer)
             if isinstance(n, ast.Return) and id(n) not in inside_chosen]
    assert len(exits) == 1, (f"{len(exits)} returns bypass the branch table; "
                             f"the mark and the shared caveats are applied at one of them")
    # That one exit assembles the verdict's own caveats with the mark and the
    # shared list, and the shared list is the gated name, not `caveats` raw.
    assembled = {n.id for n in ast.walk(exits[0]) if isinstance(n, ast.Name)}
    assert {"shared", "mark", "out"} <= assembled, sorted(assembled)
    # The outage gate on the shared caveats (review N1) is at that same exit,
    # which is what keeps it from being something each branch must remember.
    gate = [n for n in ast.walk(outer)
            if isinstance(n, ast.Assign) and {t.id for t in n.targets
                                              if isinstance(t, ast.Name)} == {"shared"}]
    assert len(gate) == 1, "the shared-caveat gate moved or was renamed"
    assert isinstance(gate[0].value, ast.IfExp), ast.dump(gate[0])
    assert "is_outage" in ast.unparse(gate[0].value.test)


def test_an_approved_drug_with_nothing_at_1um_gains_no_qualifying_caveat(compound):
    """R-W3, as a test rather than as a comment claiming a verification.

    The demoted artifact caveat is gated on `artifact and strong`. It read
    `artifact and measured` from 1e7264a until the final review -- true of the
    artifact verdict when the comment was written, and false from 8858880, which
    narrowed the verdict to `strong` and left the gate alone. On a row that was
    measured and not active the caveat reads "this qualifies the measured
    evidence below", implying a positive for the signal to account for where
    branch 4 is careful to say there is none.

    Neither committed plant holds such a row -- poppy's ten approved compounds
    have an empty `artifact` and foxglove's deslanoside is `strong` -- so
    widening the gate back passes all 373 tests without this. Proved: the
    mutation `if strong else` -> `if measured else` fails exactly here.
    """
    c = compound(max_phase=4.0, proteins_at_1uM_or_better=0, best=[],
                 screening_only=True, pains=["catechol_A(92)"],
                 forms=[{"chembl_id": "CHEMBL70", "pref_name": "X", "max_phase": 4.0,
                         "first_approval": 1984, "top_pchembl": None}])
    v = verdict(c, {})
    assert v["verdict"] == "APPROVED DRUG"
    assert not [x for x in v["caveats"] if x.startswith("this qualifies the measured ")], \
        v["caveats"]
    # The same row with something at 1 uM does get it: the gate is narrower, not gone.
    strong = compound(max_phase=4.0, screening_only=True, pains=["catechol_A(92)"],
                      forms=[{"chembl_id": "CHEMBL70", "pref_name": "X", "max_phase": 4.0,
                              "first_approval": 1984, "top_pchembl": 8.0}])
    got = verdict(strong, {})
    assert got["verdict"] == "APPROVED DRUG"
    assert len([x for x in got["caveats"] if x.startswith("this qualifies the measured ")]) == 2


def test_an_outage_on_a_connectivity_class_match_ships_no_caveat_about_the_evidence(compound):
    """Review N1, and this wave introduced it.

    Moving the outage return INTO `chosen()` put it below the shared-caveat block
    for the first time, so a step-3c outage on a connectivity-class match shipped
    the stereochemistry caveat beside NO VERDICT -- a sentence ending "the
    evidence below is the range across all of them, not one isomer's" on a row
    whose whole claim is that there is no evidence. Measured: 1 caveat before the
    wave, 2 at the head that introduced it.

    The path is real, not hypothetical. `measured_activity`'s third return is
    taken when the forms are known and step 3c's activity paging did not
    complete; it sets an outage state and LEAVES `chembl["match"]` alone, so the
    match is still "connectivity class" when `verdict()` reads it. Zero committed
    rows are in that state today, which is why it is tested from a record rather
    than from a plant.
    """
    c = compound(match="connectivity class", state=present.outage_state("ChEMBL"))
    # The record really is the shape the defect needs: an outage that kept the
    # connectivity-class match. Asserted, so this cannot pass by being the wrong row.
    assert present.is_outage(c["activity"]["state"])
    assert c["chembl"]["match"] == "connectivity class"
    v = verdict(c, {})
    assert v["verdict"] == "NO VERDICT"
    assert v["caveats"] == ["this is an outage, not a finding"]
    assert not [x for x in v["caveats"] if "stereochemistry" in x or "evidence below" in x]


def test_the_same_row_without_the_outage_does_carry_the_stereochemistry_caveat(compound):
    """The other direction, so the gate above is not a licence to drop a caveat
    that belongs. The caveat is right on every connectivity-class row that has
    evidence; it is wrong only where there is none."""
    c = compound(match="connectivity class", state="no ChEMBL record")
    assert not present.is_outage(c["activity"]["state"])
    v = verdict(c, {})
    assert v["verdict"] != "NO VERDICT"
    stereo = [x for x in v["caveats"] if "stereochemistry" in x]
    assert len(stereo) == 1, v["caveats"]
    assert "the evidence below is the range across all of them" in stereo[0]


def test_no_outage_row_in_either_plant_carries_a_caveat_about_evidence(poppy, foxglove):
    """And over the committed data, both plants. Zero rows are in the state
    today, so the loop asserts its own population rather than passing on an
    empty sweep -- the vacuity this branch has now shipped nine times."""
    rows = [c for v in (poppy, foxglove) for c in v["compounds"]
            if "dropped" not in c and c["verdict"]["verdict"] == "NO VERDICT"]
    for c in rows:
        assert c["verdict"]["caveats"] == ["this is an outage, not a finding"], c["identifier"]
    # Stated as the measurement it is: if a future run ships an outage row, this
    # test starts checking it, and the count below says it was not checking one.
    assert len(rows) == 0, f"{len(rows)} outage rows now ship; the loop above now tests them"


# Written out, not imported: these four strings reach a reader, and a test that
# imported the table would pass whatever the table said. Every one keeps its
# scope -- absence from ChEMBL is not absence from the world, so the state with
# the weakest evidence may not carry the strongest claim.
REASONS = {
    "no ChEMBL record": "not in ChEMBL — never tested there",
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


def test_every_committed_no_potency_row_states_the_reason_its_own_state_implies(
        poppy, foxglove):
    """The mapping, over the published files rather than over synthetic input.

    Both no-potency verdicts and the reason beside them were pinned only on
    inputs a test built, so all 287 committed reasons could have drifted from the
    state they are derived from -- in a regeneration, or by an edit to the table
    -- with nothing in the suite noticing.

    Against the live table, so an edit to the copy that is not followed by a
    regeneration fails here rather than shipping a file that disagrees with the
    code behind it. REASONS above pins what the table itself may say, written
    out, and the two assertions together are what the equality means.
    """
    rows = [c for v in (poppy, foxglove) for c in v["compounds"]
            if "dropped" not in c and c["verdict"]["verdict"].startswith("NO POTENCY MEASURED")]
    for c in rows:
        state = c["activity"]["state"]
        assert c["verdict"]["no_potency_reason"] == chain.NO_POTENCY_REASONS[state], (
            c["identifier"])
        assert chain.NO_POTENCY_REASONS[state] == REASONS[state]
    # The population, stated: an empty sweep would pass the loop above saying
    # nothing at all, and 287 of the 438 surviving rows across both plants are
    # no-potency rows -- 161 poppy, 126 foxglove.
    assert len(rows) == 287, f"{len(rows)} no-potency rows ship, not 287"
    # And every one of the four states really is represented, so the loop is not
    # checking one row-kind 287 times.
    assert {c["activity"]["state"] for c in rows} == set(REASONS)


def test_drug_like_split_and_reason_on_the_row():
    c = c_with_state("no ChEMBL record")
    c["drug_likeness"] = {"qed": 0.5, "lipinski_violations": 0, "pains": []}
    v = chain.verdict(c, {})
    assert v["verdict"] == "NO POTENCY MEASURED, DRUG-LIKE"
    assert v["no_potency_reason"] == "not in ChEMBL — never tested there"


@pytest.mark.parametrize("dl", [
    {"qed": 0.4999, "lipinski_violations": 0, "pains": []},
    {"qed": 0.9, "lipinski_violations": 1, "pains": []},
    {"qed": 0.9, "lipinski_violations": 0, "pains": ["quinone_A(370)"]},
])
def test_not_drug_like_when_any_criterion_fails(dl):
    c = c_with_state("measured")
    c["drug_likeness"] = dl
    v = chain.verdict(c, {})
    assert v["verdict"] == "NO POTENCY MEASURED, NOT DRUG-LIKE"
    assert v["no_potency_reason"] == "tested, no potency number recorded"


def test_a_pains_row_with_no_number_is_never_called_an_artifact():
    c = c_with_state("no ChEMBL record")
    c["drug_likeness"] = {"qed": 0.9, "lipinski_violations": 0,
                          "pains": ["quinone_A(370)"]}
    assert chain.verdict(c, {})["verdict"] != "PROBABLY AN ASSAY ARTIFACT"


def test_an_outage_row_is_not_swept_into_either_new_bucket():
    c = c_with_state("ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')")
    assert chain.verdict(c, {})["verdict"] == "NO VERDICT"


@pytest.mark.parametrize("dl,expected", [
    ({"qed": 0.9, "lipinski_violations": 0, "pains": ["quinone_A(370)"]},
     "not drug-like: PAINS match (quinone_A(370))"),
    ({"qed": 0.9, "lipinski_violations": 2, "pains": []},
     "not drug-like: 2 Lipinski violations"),
    ({"qed": 0.3, "lipinski_violations": 1, "pains": ["catechol_A(92)"]},
     "not drug-like: 1 Lipinski violation; PAINS match (catechol_A(92)); QED 0.3 is low"),
    ({"qed": 0.49, "lipinski_violations": 0, "pains": []},
     "QED 0.49 is low; shape is not promising either"),
])
def test_a_not_drug_like_row_names_what_disqualified_it(dl, expected):
    c = c_with_state("no ChEMBL record")
    c["drug_likeness"] = dl
    v = chain.verdict(c, {})
    assert v["verdict"] == NOT_DRUG_LIKE
    assert v["because"][1] == expected
    assert "drug-like shape" not in " ".join(v["because"])


@pytest.mark.parametrize("plant", ["poppy", "foxglove"])
def test_no_committed_not_drug_like_row_calls_its_shape_drug_like(plant, request):
    result = request.getfixturevalue(plant)
    rows = [c for c in result["compounds"] if isinstance(c.get("verdict"), dict)
            and c["verdict"]["verdict"] == NOT_DRUG_LIKE]
    assert rows, "no NOT DRUG-LIKE rows, so this checks nothing"
    for c in rows:
        assert not any("drug-like shape" in b for b in c["verdict"]["because"]), c["identifier"]
