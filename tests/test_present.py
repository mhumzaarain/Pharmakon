"""The one formatting layer, tested against the committed poppy result.

What these tests are for: the CLI and the page (Tasks 9-11) must say the same
thing about the same compound, so every user-visible string comes from
present.py. These tests pin the claims that would be easiest to break while
reformatting -- the two columns stay separate, a skeleton-level phase keeps its
star, a name is never shortened, and the four kinds of nothing never read alike.
"""
import json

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
    assert chain.VERDICTS is present.VERDICTS
    assert chain.DASH is present.DASH
    assert chain.label is present.label


# --------------------------------------- no Python object reaches a reader
def test_counts_prose_is_deterministic_and_never_a_dict_repr():
    assert present.counts_prose({"B": 1, "C": 3, "A": 1}) == "3 C, 1 A, 1 B"
    assert present.counts_prose({}) == "nothing"
    # "; " where a name holds a comma of its own, so the separators stay legible.
    assert present.counts_prose({"MEASURED, NOT ACTIVE": 2, "NOTHING MEASURED": 9},
                                separator="; ") == "9 NOTHING MEASURED; 2 MEASURED, NOT ACTIVE"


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
    assert tally.startswith("across all 259 survivors: 161 NOTHING MEASURED; ")
    assert "1607 ORGANISM" in excluded
    # The numbers stay available as numbers, so nothing has to parse the prose.
    assert view["verdicts"]["tally"]["NOTHING MEASURED"] == 161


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


def test_no_stored_sentence_in_the_result_file_says_None_or_shows_a_repr(poppy):
    """The committed file holds sentences, and Task 9 renders `because` to a
    reader. A repr frozen into data is a repr presentation cannot reach."""
    stored = [poppy["step2_coconut"]["note"]]
    for c in poppy["compounds"]:
        v = c.get("verdict") or {}
        stored += list(v.get("because") or []) + list(v.get("caveats") or [])
        if v.get("headline"):
            stored.append(v["headline"])
    assert len(stored) > 1000
    for s in stored:
        assert "None" not in s
        assert "{'" not in s and "': " not in s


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
    assert "max_phase=-" in out
    assert "[-]" in out                              # the record's organism
    assert "form CHEMBL70         -  " in out        # and its name


def test_the_show_block_prints_the_headline_too(poppy, capsys):
    """--show is the path for someone who cares about one compound, so it is the
    worst place to omit the self-explaining sentence."""
    c = find(poppy, "CNP0102713.0")
    chain.detail(c, poppy["proteins"])
    assert c["verdict"]["headline"] in capsys.readouterr().out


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
    """The paired caveat of a NOTHING MEASURED lead says what the lead says, so
    printing both is redundant; every other caveat is a qualifier the headline
    does NOT carry, and dropping one would leave a verdict unqualified."""
    lead, paired = present.NO_DATA_SENTENCES["no ChEMBL record"]
    family = ("NOT a new lead: skeleton family CNP0144618 already contains an approved drug "
              "(morphine (CHEMBL70)), so this is a relative of a developed compound, not an "
              "untouched one")
    isomer = "cannot reach the top tier: which isomer this record refers to is unknown"
    v = {"verdict": "NOTHING MEASURED",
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
    v = {"verdict": "NOTHING MEASURED",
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
    assert len(dropped) == poppy["verdict_tally"]["NOTHING MEASURED"] == 161
    assert kept == 132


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
