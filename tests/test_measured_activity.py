"""Pins what measured_activity() and _form_stats() do today."""
from server import present
from server.chain import _form_stats, measured_activity

OUTAGE = "ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')"
P = "SINGLE PROTEIN"


def exact(*forms):
    return {"match": "exact", "evidence_level": "compound", "forms": list(forms)}


def test_only_single_protein_targets_are_counted(form, act, targets):
    """Cell lines and ORGANISM entries make raw target counts meaningless."""
    t = targets({"CHEMBL233": P, "CHEMBL999": "CELL-LINE", "CHEMBL888": "ORGANISM"})
    m = measured_activity(exact(form("CHEMBL70", [
        act("CHEMBL233", 8.0, "Ki"), act("CHEMBL999", 9.9, "IC50"),
        act("CHEMBL888", 9.9, "IC50")])), t)
    assert m["proteins_tested"] == 1
    assert m["records_all"] == 3 and m["records_single_protein"] == 1
    assert m["excluded_target_types"] == {"CELL-LINE": 1, "ORGANISM": 1}
    assert [b["target_chembl_id"] for b in m["best"]] == ["CHEMBL233"]


def test_incomplete_activities_is_an_outage_not_an_absence(form, targets):
    m = measured_activity(exact(form("CHEMBL70", [], complete=False)), targets({}))
    assert m["state"].startswith("ChEMBL DID NOT ANSWER")
    assert m["state"] == OUTAGE
    assert m["evidence_level"] == "compound"
    assert [f["chembl_id"] for f in m["forms"]] == ["CHEMBL70"]


def test_activities_never_fetched_is_an_outage(form, targets):
    f = form("CHEMBL70", [])
    f["activities"] = None
    assert measured_activity(exact(f), targets({}))["state"] == OUTAGE


def test_target_missing_from_the_target_lookup_is_an_outage(form, act, targets):
    """A target id we could not resolve means the picture is incomplete."""
    m = measured_activity(exact(form("CHEMBL70", [act("CHEMBL_UNKNOWN", 8.0, "Ki")])),
                          targets({}))
    assert m["state"].startswith("ChEMBL DID NOT ANSWER")


def test_one_unanswered_form_makes_the_whole_class_an_outage(form, act, targets):
    t = targets({"CHEMBL233": P})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
                           "forms_in_chembl": 2, "forms": [
        form("CHEMBL70", [act("CHEMBL233", 9.0, "Ki")]),
        form("CHEMBL2", [], complete=False)]}, t)
    assert m["state"] == OUTAGE and m["evidence_level"] == "skeleton"
    assert "proteins_tested" not in m


def test_lookup_failed_and_empty_forms_are_outages(targets):
    for chembl in ({"match": "lookup failed", "evidence_level": None, "forms": []},
                   {"match": "exact", "evidence_level": "compound", "forms": []}):
        m = measured_activity(chembl, targets({}))
        assert m == {"state": OUTAGE, "evidence_level": None, "forms": []}


# ------------------------------- step 3's own record of who failed, and why
# step3_molecules asks two different services, so it is the only place that
# knows which one refused. These drive it with a fake `fetch` rather than
# asserting about measured_activity's input, because the defect being pinned is
# that step3_molecules threw the answer away.
def _molecules(*keys):
    return [{"standard_inchi_key": k} for k in keys]


def _fake_fetch(answers):
    """A `fetch` that answers per (step, database), or None to mean "it failed"."""
    def fetch(step, database, url, body=None):
        return answers[(step, database)]
    return fetch


KEY = "AAAAAAAAAAAAAA-BBBBBBBBBB-C"


def test_a_failed_form_lookup_is_an_outage_not_a_smaller_class(monkeypatch):
    """`(data or {})` used to swallow this call's failure.

    UniChem named two ChEMBL members of the connectivity class and ChEMBL then
    did not answer for them. The forms simply did not arrive, so the class read
    as one with no members -- "lookup failed" with nothing saying a database had
    gone down, or, had one of two batches answered, as a class with half its
    members and a range computed over the half that came back. That is an outage
    wearing absence's clothes.
    """
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({
        ("3a", "ChEMBL"): {"molecules": []},                      # no exact match
        ("3b", "UniChem"): {"sources": [{"compoundId": "CHEMBL1", "shortName": "chembl"},
                                        {"compoundId": "CHEMBL2", "shortName": "chembl"}]},
        ("3b", "ChEMBL"): None,                                   # ... and ChEMBL refuses
    }))
    compounds = _molecules(KEY)
    chain.step3_molecules(compounds)
    rec = compounds[0]["chembl"]
    assert rec["match"] == "lookup failed"
    assert rec["database"] == "ChEMBL"      # ChEMBL is what failed here, and it is named
    assert rec["forms"] == []
    # And it reaches a reader as an outage rather than as an empty class.
    m = measured_activity(rec, {})
    assert present.is_outage(m["state"]) and "aggregates" not in m


def test_a_failed_connectivity_search_names_unichem(monkeypatch):
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({
        ("3a", "ChEMBL"): {"molecules": []},
        ("3b", "UniChem"): None,
    }))
    compounds = _molecules(KEY)
    chain.step3_molecules(compounds)
    assert compounds[0]["chembl"] == {"match": "lookup failed", "evidence_level": None,
                                      "forms": [], "database": "UniChem"}


def test_unichem_answering_with_no_chembl_members_is_not_an_outage(monkeypatch):
    """The distinction the whole file exists for: UniChem answered, and the
    answer was that ChEMBL holds nothing for this connectivity block."""
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({
        ("3a", "ChEMBL"): {"molecules": []},
        ("3b", "UniChem"): {"sources": []},
    }))
    compounds = _molecules(KEY)
    chain.step3_molecules(compounds)
    assert compounds[0]["chembl"]["match"] == "not in ChEMBL"
    assert measured_activity(compounds[0]["chembl"], {})["state"] == "no ChEMBL record"


def test_the_outage_names_the_database_that_actually_failed(targets):
    """UniChem's nine HTTP 500s on the foxglove run all read "ChEMBL did not
    answer", while ChEMBL answered every call it was given. Reporting an outage
    was right; naming a service that worked is a false provenance claim."""
    m = measured_activity({"match": "lookup failed", "evidence_level": None, "forms": [],
                           "database": "UniChem"}, targets({}))
    assert m["state"] == "UniChem DID NOT ANSWER (unknown, not 'nothing measured')"
    assert "ChEMBL" not in m["state"]
    # Still an outage to everything that reads one, and still no counts.
    assert present.is_outage(m["state"]) and "aggregates" not in m


def test_an_outage_with_no_database_recorded_still_reads_as_one(targets):
    """A result file written before the database was recorded says ChEMBL, which
    is what it always said; it must keep loading and keep reading as an outage."""
    m = measured_activity({"match": "lookup failed", "evidence_level": None, "forms": []},
                          targets({}))
    assert m["state"] == OUTAGE and present.is_outage(OUTAGE)


def test_not_in_chembl_is_a_distinct_state(targets):
    m = measured_activity({"match": "not in ChEMBL", "evidence_level": None,
                           "forms": []}, targets({}))
    assert m["state"] == "no ChEMBL record"
    assert m["state"] != OUTAGE


def test_in_chembl_with_no_activities_is_nothing_measured(form, targets):
    m = measured_activity(exact(form("CHEMBL70", [])), targets({}))
    assert m["state"] == "in ChEMBL, nothing measured"
    assert m["records_all"] == 0 and m["proteins_tested"] == 0
    assert m["best"] == []
    assert m["screening_only"] is False and m["top_is_screening"] is False
    assert m["max_phase"] is None


def test_records_only_on_non_proteins_is_its_own_state(form, act, targets):
    t = targets({"CHEMBL999": "CELL-LINE"})
    m = measured_activity(exact(form("CHEMBL70", [act("CHEMBL999", 9.0, "IC50")])), t)
    assert m["state"] == "records exist, none on a single protein"
    assert m["proteins_with_potency"] == 0 and m["best"] == []


def test_protein_records_without_pchembl_are_measured_but_not_potent(form, act, targets):
    t = targets({"CHEMBL233": P})
    m = measured_activity(exact(form("CHEMBL70", [act("CHEMBL233", None, "Ki")])), t)
    assert m["state"] == "measured"
    assert m["proteins_tested"] == 1 and m["proteins_with_potency"] == 0
    assert m["screening_only"] is False and m["best"] == []


def test_connectivity_class_aggregates_every_form_and_keeps_the_range(form, act, targets):
    t = targets({"CHEMBL233": P, "CHEMBL270": P})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 2, "forms": [
            form("CHEMBL70", [act("CHEMBL233", 9.85, "Ki")], max_phase=4.0),
            form("CHEMBL409938", [act("CHEMBL270", 9.49, "IC50")])]}, t)
    assert m["evidence_level"] == "skeleton"
    assert m["proteins_tested"] == 2
    assert [f["top_pchembl"] for f in m["forms"]] == [9.85, 9.49]
    assert m["max_phase"] == 4.0   # the CLASS's phase, marked 4* downstream


def test_class_best_for_a_shared_target_comes_from_the_strongest_form(form, act, targets):
    t = targets({"CHEMBL233": P})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 2, "forms": [
            form("CHEMBL_A", [act("CHEMBL233", 6.5, "Ki")]),
            form("CHEMBL_B", [act("CHEMBL233", 8.5, "IC50")])]}, t)
    assert m["proteins_tested"] == 1 and m["proteins_with_potency"] == 1
    assert len(m["best"]) == 1
    assert (m["best"][0]["pchembl"], m["best"][0]["form"]) == (8.5, "CHEMBL_B")
    assert [f["top_pchembl"] for f in m["forms"]] == [6.5, 8.5]


def test_best_is_deduplicated_by_target(form, act, targets):
    t = targets({"CHEMBL233": P})
    m = measured_activity(exact(form("CHEMBL70", [
        act("CHEMBL233", 7.0, "Ki"), act("CHEMBL233", 9.0, "Ki")])), t)
    assert len(m["best"]) == 1 and m["best"][0]["pchembl"] == 9.0


def test_best_is_the_targets_ranked_by_pchembl(form, act, targets):
    """Ordering, strongest first. The cut-off itself is pinned in
    test_aggregates.py: Task 4 widened `best` from three records to ten."""
    ids = ["T1", "T2", "T3", "T4"]
    t = targets({i: P for i in ids})
    m = measured_activity(exact(form("CHEMBL70", [
        act("T1", 5.0, "Ki"), act("T2", 9.0, "Ki"), act("T3", 7.0, "Ki"),
        act("T4", 8.0, "Ki")])), t)
    assert [b["target_chembl_id"] for b in m["best"]] == ["T2", "T4", "T3", "T1"]
    assert m["proteins_with_potency"] == 4


def test_ranked_entry_carries_target_name_organism_and_uniprot(form, act, targets):
    t = targets({"CHEMBL233": (P, "Rattus norvegicus")})
    b = measured_activity(exact(form("CHEMBL70", [act("CHEMBL233", 8.0, "Ki")])), t)["best"][0]
    assert b == {"pchembl": 8.0, "type": "Ki", "target": "name of CHEMBL233",
                 "organism": "Rattus norvegicus", "target_chembl_id": "CHEMBL233",
                 "assay_chembl_id": None, "document_chembl_id": None,
                 "uniprot": ["ACC_CHEMBL233"], "form": "CHEMBL70"}


def test_potency_threshold_is_one_micromolar(form, act, targets):
    t = targets({"CHEMBL233": P, "CHEMBL270": P})
    m = measured_activity(exact(form("CHEMBL70", [
        act("CHEMBL233", 6.0, "Ki"), act("CHEMBL270", 5.99, "Ki")])), t)
    assert m["proteins_at_1uM_or_better"] == 1
    assert m["forms"][0]["proteins_at_1uM_or_better"] == 1
    assert m["proteins_with_potency"] == 2


def test_screening_only_when_every_best_is_a_potency_readout(form, act, targets):
    t = targets({"CHEMBL233": P})
    m = measured_activity(exact(form("CHEMBL70", [act("CHEMBL233", 8.5, "Potency")])), t)
    assert m["screening_only"] is True and m["top_is_screening"] is True


def test_one_real_assay_clears_screening_only_but_top_can_still_be_screening(
        form, act, targets):
    t = targets({"CHEMBL233": P, "CHEMBL270": P})
    m = measured_activity(exact(form("CHEMBL70", [
        act("CHEMBL233", 9.0, "Potency"), act("CHEMBL270", 7.0, "Ki")])), t)
    assert m["screening_only"] is False
    assert m["top_is_screening"] is True


def test_max_phase_is_the_highest_across_forms_and_none_when_unset(form, act, targets):
    t = targets({"CHEMBL233": P})
    base = {"match": "connectivity class", "evidence_level": "skeleton", "forms_in_chembl": 2}
    m = measured_activity({**base, "forms": [
        form("A", [act("CHEMBL233", 7.0, "Ki")], max_phase=2.0),
        form("B", [act("CHEMBL233", 7.0, "Ki")], max_phase=3.0)]}, t)
    assert m["max_phase"] == 3.0
    m = measured_activity({**base, "forms": [form("A", []), form("B", [])]}, t)
    assert m["max_phase"] is None


def test_form_stats_unanswered_form_reports_only_identity(form, targets):
    s = _form_stats(form("CHEMBL70", [], complete=False, max_phase=4.0), targets({}))
    assert s["answered"] is False and s["chembl_id"] == "CHEMBL70"
    assert s["max_phase"] == 4.0 and "ranked" not in s


def test_form_stats_best_by_target_keeps_the_strongest_record(form, act, targets):
    t = targets({"CHEMBL233": P})
    s = _form_stats(form("CHEMBL70", [act("CHEMBL233", 7.0, "Ki"),
                                      act("CHEMBL233", 9.0, "IC50")]), t)
    assert s["answered"] is True
    assert s["best_by_target"] == {"CHEMBL233": (9.0, "IC50")}
    assert s["top_pchembl"] == 9.0 and s["proteins_tested"] == ["CHEMBL233"]
    assert s["excluded_target_types"] == {P: 2}


def test_strong_record_first_still_wins_within_a_form(form, act, targets):
    """Order matters: a last-wins reduction would report 7.0 here."""
    t = targets({"CHEMBL233": P})
    m = measured_activity(exact(form("CHEMBL70", [
        act("CHEMBL233", 9.0, "IC50"), act("CHEMBL233", 7.0, "Ki")])), t)
    assert m["best"][0]["pchembl"] == 9.0 and m["best"][0]["type"] == "IC50"
    assert m["forms"][0]["top_pchembl"] == 9.0
    s = _form_stats(form("CHEMBL70", [act("CHEMBL233", 9.0, "IC50"),
                                      act("CHEMBL233", 7.0, "Ki")]), t)
    assert s["best_by_target"] == {"CHEMBL233": (9.0, "IC50")}


def test_strong_form_first_still_wins_across_forms(form, act, targets):
    t = targets({"CHEMBL233": P})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 2, "forms": [
            form("CHEMBL_A", [act("CHEMBL233", 8.5, "IC50")]),
            form("CHEMBL_B", [act("CHEMBL233", 6.5, "Ki")])]}, t)
    assert (m["best"][0]["pchembl"], m["best"][0]["form"]) == (8.5, "CHEMBL_A")
    assert m["proteins_at_1uM_or_better"] == 1 and m["proteins_with_potency"] == 1


def test_record_counts_and_excluded_types_are_summed_over_forms(form, act, targets):
    """Per-form numbers differ, so summing and last-form-wins give different totals."""
    t = targets({"T1": P, "T2": P, "C1": "CELL-LINE", "O1": "ORGANISM"})
    m = measured_activity({"match": "connectivity class", "evidence_level": "skeleton",
        "forms_in_chembl": 3, "forms": [
            form("A", [act("T1", 7.0, "Ki"), act("T1", 6.0, "Ki"), act("C1", 5.0, "IC50"),
                       act("C1", 5.0, "IC50"), act("O1", 5.0, "IC50")]),
            form("B", [act("T2", 8.0, "Ki"), act("C1", 5.0, "IC50")]),
            form("C", [act("T1", 7.5, "Ki")])]}, t)
    assert m["records_all"] == 8             # 5 + 2 + 1
    assert m["records_single_protein"] == 4  # 2 + 1 + 1
    assert m["excluded_target_types"] == {"CELL-LINE": 3, "ORGANISM": 1}
    assert m["proteins_tested"] == 2         # T1 shared by A and C: union, not a sum
    assert [f["records_single_protein"] for f in m["forms"]] == [2, 1, 1]


# ------------------- a well-formed answer containing nothing is not a finding
# Review C3/C4, and the sweep behind them. `fetch` returns None for a refusal and
# that was handled everywhere. What was not: an HTTP 200 whose parsed body does
# not carry the key the caller reads. `answered(data, key)` is the one test now
# used at every fetch site, and these pin both of its directions -- a MISSING key
# is an outage, a key present and EMPTY is a finding.
def test_answered_separates_a_missing_key_from_an_empty_one():
    from server.chain import answered
    assert answered({"sources": []}, "sources") is True          # looked, found none
    assert answered({"sources": None}, "sources") is True        # looked, found none
    assert answered({}, "sources") is False                      # said nothing
    assert answered({"error": "x"}, "sources") is False
    assert answered(None, "sources") is False


def test_a_unichem_200_with_no_sources_key_is_an_outage_not_absence_from_chembl(monkeypatch):
    """C4. `data.get("sources") or []` collapsed two different claims.

    "UniChem says no ChEMBL entry shares this connectivity block" is a finding.
    "UniChem returned a body that says nothing" is an outage. The second used to
    fall through to {"match": "not in ChEMBL"}, which measured_activity treats as
    an answer and gives _zero_aggregates -- so the row affirmatively asserted
    absence from ChEMBL on the strength of a response that said nothing, and
    _zero_aggregates' invariant ("aggregates present iff ChEMBL answered") was
    violated because nothing had answered.
    """
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({
        ("3a", "ChEMBL"): {"molecules": []},
        ("3b", "UniChem"): {},                      # HTTP 200, and no `sources`
    }))
    compounds = _molecules(KEY)
    chain.step3_molecules(compounds)
    rec = compounds[0]["chembl"]
    assert rec["match"] == "lookup failed" and rec["database"] == "UniChem"
    m = measured_activity(rec, {})
    assert present.is_outage(m["state"]) and "aggregates" not in m
    # And not one word of the absence claim it used to make.
    assert m["state"] != "no ChEMBL record"


def test_a_chembl_200_with_no_molecules_key_is_an_outage_for_that_batch(monkeypatch):
    """The same shape at step 3a, where `data["molecules"]` raised KeyError."""
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({("3a", "ChEMBL"): {}}))
    compounds = _molecules(KEY)
    chain.step3_molecules(compounds)
    assert compounds[0]["chembl"] == {"match": "lookup failed", "evidence_level": None,
                                      "forms": [], "database": "ChEMBL"}


def test_a_chembl_200_with_no_activities_key_leaves_the_form_unanswered(monkeypatch):
    """Step 3c. A page that did not arrive may not read as the complete list."""
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({("3c", "ChEMBL"): {}}))
    compounds = [{"chembl": {"match": "exact", "evidence_level": "compound",
                             "forms": [{"molecule": {"molecule_chembl_id": "CHEMBL70"}}]}}]
    chain.step3_activities(compounds)
    form = compounds[0]["chembl"]["forms"][0]
    assert form["complete"] is False and form["activity_total"] is None
    m = measured_activity(compounds[0]["chembl"], {})
    assert present.is_outage(m["state"]) and "aggregates" not in m


def test_a_gbif_200_with_no_match_type_does_not_read_as_an_accepted_name(monkeypatch):
    """A body with no `matchType` used to yield ok=True with every field None.

    run_chain's guard tests `match_type == "NONE"`, so None passed it and the run
    swept COCONUT for the typed name as though GBIF had accepted it -- a step-1
    line on the page claiming a resolution nobody made.
    """
    from server import chain
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: {})
    assert chain.step1_gbif("Papaver somniferum") == {"ok": False}
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: {"matchType": "NONE"})
    assert chain.step1_gbif("zzz")["ok"] is True       # GBIF answered: no match


def test_a_coconut_200_with_no_data_block_is_a_page_that_did_not_arrive(monkeypatch):
    """Step 2. `data["data"] if data else None` raised KeyError on a 200 with no
    `data` block; the sweep treats a missing page as missing, and `ok` stays
    False unless the union reaches COCONUT's own total, so a page that did not
    arrive can never read as a complete sweep.

    The body is non-empty on purpose. `{}` is falsy, so `if data else None`
    happens to handle it; the shape that broke is a 200 that says something
    other than the answer -- an error envelope, a rate-limit notice -- which is
    truthy and has no `data` block.
    """
    from server import chain
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: {"message": "too many requests"})
    assert chain._coconut_page("Papaver somniferum", 100, 1) is None
    s2 = chain.step2_coconut("Papaver somniferum")
    assert s2["ok"] is False and s2["total"] is None and s2["compounds"] == []
    # A real page still comes through.
    monkeypatch.setattr(chain, "fetch", lambda *a, **k: {
        "data": {"total": 1, "last_page": 1,
                 "data": [{"identifier": "CNP0000001.0"}]}})
    s2 = chain.step2_coconut("Papaver somniferum")
    assert s2["ok"] is True and [c["identifier"] for c in s2["compounds"]] == ["CNP0000001.0"]


def test_unichem_not_found_is_a_negative_finding_not_an_outage(monkeypatch):
    """{"response": "Not found"} means UniChem has no entry for this key.
    It must reach "not in ChEMBL", never an outage state."""
    from server import chain
    monkeypatch.setattr(chain, "fetch", _fake_fetch({
        ("3a", "ChEMBL"): {"molecules": []},
        ("3b", "UniChem"): {"response": "Not found"},
    }))
    compounds = _molecules(KEY)
    chain.step3_molecules(compounds)
    assert compounds[0]["chembl"]["match"] == "not in ChEMBL"
    assert measured_activity(compounds[0]["chembl"], {})["state"] == "no ChEMBL record"


def test_a_body_with_neither_sources_nor_not_found_is_still_an_outage(monkeypatch):
    """Only the one documented not-found body is an answer; anything else that
    lacks `sources` stays an outage, so the two cases cannot be collapsed again."""
    from server import chain
    for body in ({"unexpected": 1}, {"response": "Not found", "extra": 1}, {}):
        monkeypatch.setattr(chain, "fetch", _fake_fetch({
            ("3a", "ChEMBL"): {"molecules": []},
            ("3b", "UniChem"): body,
        }))
        compounds = _molecules(KEY)
        chain.step3_molecules(compounds)
        assert compounds[0]["chembl"] == {"match": "lookup failed", "evidence_level": None,
                                          "forms": [], "database": "UniChem"}, body


def test_citation_carries_the_assay_and_the_paper(form, act, targets):
    a = act("CHEMBL233", 7.0, "Ki")
    a["assay_chembl_id"] = "CHEMBL751234"
    a["document_chembl_id"] = "CHEMBL1148466"
    s = _form_stats(form("CHEMBL70", [a]), targets({"CHEMBL233": P}))
    cite = s["ranked"][0]
    assert cite["assay_chembl_id"] == "CHEMBL751234"
    assert cite["document_chembl_id"] == "CHEMBL1148466"
    quantified = s["best_quantified_by_target"]["CHEMBL233"]
    assert quantified["assay_chembl_id"] == "CHEMBL751234"
    assert quantified["document_chembl_id"] == "CHEMBL1148466"


def test_a_record_missing_both_ids_yields_none_not_a_keyerror(form, act, targets):
    s = _form_stats(form("CHEMBL70", [act("CHEMBL233", 7.0, "Ki")]),
                    targets({"CHEMBL233": P}))
    cite = s["ranked"][0]
    assert cite["assay_chembl_id"] is None and cite["document_chembl_id"] is None
    quantified = s["best_quantified_by_target"]["CHEMBL233"]
    assert quantified["assay_chembl_id"] is None
    assert quantified["document_chembl_id"] is None


def _cited(target_id, pchembl, standard_type, assay, document):
    """One activity record with its own assay and its own paper.

    The `act` fixture takes neither id, and a citation test that cannot vary them
    between two records on one target cannot see which record was cited.
    """
    return {"target_chembl_id": target_id, "standard_type": standard_type,
            "pchembl_value": str(pchembl), "assay_chembl_id": assay,
            "document_chembl_id": document}


def test_the_citation_names_the_record_that_produced_the_number(form, targets):
    """Two records on ONE target, so the ids can only come from one of them.

    The reviewer's mutation -- store `acts[0]` instead of the winning record --
    passed all 540 tests, because every existing citation test uses a single
    record per target and cannot tell the winner from the form's first record.
    Morphine's pChEMBL 9.85 IC50 would have been attributed to a *Relative molar
    potency* record against a different target.
    """
    s = _form_stats(form("CHEMBL70", [
        _cited("CHEMBL233", 6.0, "Ki", "CHEMBL_ASSAY_LOSER", "CHEMBL_DOC_LOSER"),
        _cited("CHEMBL233", 9.85, "IC50", "CHEMBL_ASSAY_WINNER", "CHEMBL_DOC_WINNER"),
    ]), targets({"CHEMBL233": P}))
    cite = s["ranked"][0]
    assert cite["pchembl"] == 9.85 and cite["type"] == "IC50"
    assert cite["assay_chembl_id"] == "CHEMBL_ASSAY_WINNER"
    assert cite["document_chembl_id"] == "CHEMBL_DOC_WINNER"


def test_the_quantified_citation_names_the_quantified_winner(form, targets):
    """The symmetric case: the strongest record on the target is a screening
    readout, so the quantified map's winner is a DIFFERENT record from `best`'s.

    `best_quantified_by_target` exists precisely because the two must stay apart;
    its citation has to come from the record it actually reduced over, not from
    the strongest record on the target and not from the form's first.
    """
    s = _form_stats(form("CHEMBL70", [
        _cited("CHEMBL233", 5.0, "Ki", "CHEMBL_ASSAY_WEAK", "CHEMBL_DOC_WEAK"),
        _cited("CHEMBL233", 9.5, "Potency", "CHEMBL_ASSAY_SCREEN", "CHEMBL_DOC_SCREEN"),
        _cited("CHEMBL233", 7.0, "IC50", "CHEMBL_ASSAY_QUANT", "CHEMBL_DOC_QUANT"),
    ]), targets({"CHEMBL233": P}))
    assert s["ranked"][0]["assay_chembl_id"] == "CHEMBL_ASSAY_SCREEN"
    quantified = s["best_quantified_by_target"]["CHEMBL233"]
    assert quantified["pchembl"] == 7.0 and quantified["type"] == "IC50"
    assert quantified["assay_chembl_id"] == "CHEMBL_ASSAY_QUANT"
    assert quantified["document_chembl_id"] == "CHEMBL_DOC_QUANT"


def test_a_tied_maximum_cites_the_same_record_whatever_the_response_order(form, targets):
    """85 of the 704 committed citations are one of several records tied at the
    target's maximum, and 35 of those ties span two or more papers.
    Foxglove's `CNP0166169.1` at 6.3 against `CHEMBL4838` is the sharp case:
    response order decided which paper the file named as the source, and a
    regeneration could move it with no data change at all.
    """
    # The real pairs from that case, each assay with its own paper:
    # CHEMBL857543 reported in CHEMBL1130193, CHEMBL750866 in CHEMBL1133742.
    # CHEMBL750866 sorts below CHEMBL857543, so it is the winner, and the paper
    # asserted below is its own -- which is what the shipped file names.
    a = _cited("CHEMBL233", 6.3, "IC50", "CHEMBL857543", "CHEMBL1130193")
    b = _cited("CHEMBL233", 6.3, "IC50", "CHEMBL750866", "CHEMBL1133742")
    for order in ([a, b], [b, a]):
        s = _form_stats(form("CHEMBL70", order), targets({"CHEMBL233": P}))
        # Lowest assay id among equals, so the choice is reproducible -- and the
        # paper comes from that record, not from whichever arrived first.
        assert s["ranked"][0]["assay_chembl_id"] == "CHEMBL750866"
        assert s["ranked"][0]["document_chembl_id"] == "CHEMBL1133742"
        quantified = s["best_quantified_by_target"]["CHEMBL233"]
        assert quantified["assay_chembl_id"] == "CHEMBL750866"
        assert quantified["document_chembl_id"] == "CHEMBL1133742"


def test_ranked_orders_tied_targets_the_same_way_whatever_the_response_order(form, targets):
    """`ranked` is a stable sort on pChEMBL alone, so two TARGETS tied at the same
    value came back in response order -- and `best[0]` is the record every
    headline quotes as the strongest."""
    a = _cited("CHEMBL233", 7.0, "IC50", "CHEMBL_ASSAY_A", "CHEMBL_DOC_A")
    b = _cited("CHEMBL244", 7.0, "IC50", "CHEMBL_ASSAY_B", "CHEMBL_DOC_B")
    t = targets({"CHEMBL233": P, "CHEMBL244": P})
    for order in ([a, b], [b, a]):
        s = _form_stats(form("CHEMBL70", order), t)
        assert [r["assay_chembl_id"] for r in s["ranked"]] == ["CHEMBL_ASSAY_A",
                                                               "CHEMBL_ASSAY_B"]
