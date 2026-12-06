"""Every user-visible string, built once, for both of Pharmakon's readers.

The terminal (server/chain.py) and the page (Tasks 9-11) must never say
different things about the same compound. The way to guarantee that is not
discipline, it is structure: the sentences live here, both readers call the same
function for them, and neither can quietly reword one.

What this module owns
    copy          every heading, note, gloss and sentence a reader sees
    views         `compound_view` and `plant_view`: the semantic values behind
                  those sentences, with nullable fields collapsed to "-" or
                  omitted, never interpolated as the string "None"

What chain.py keeps
    terminal layout only -- column widths, the 24-character name column, the
    90-character example clip, indentation -- plus two raw numeric dumps whose
    exact shape the render snapshot froze (see the comments at `detail`). None of
    those limits may reach a string here: a name clipped in the *string* is data
    loss, and the page would show the clipped string.

The honesty rules these strings exist to keep
    Nothing says a compound *will* work as a drug. The strongest claim available
      is "worth investigating" or "already investigated".
    Drug-likeness and measured activity are two columns and never one score.
    Volume of records measures research attention, not efficacy.
    "No data", "no activity" and "an outage" are three different claims and are
      never rendered alike.
    Connectivity-only evidence says "this skeleton has", never "this compound
      has".
    A caveat is a qualifier on the verdict, so it renders beside the verdict and
      the headline -- never only behind a click. Records and proteins are
      evidence, and those may sit underneath.

This module imports nothing from chain.py, deliberately: `python
server/chain.py` runs with only server/ on sys.path, so an import back into
chain would either fail there or load a second copy of it. The one domain
literal both files therefore hold is SCREENING_TYPE, pinned by a test in
tests/test_present.py.
"""

from __future__ import annotations

# A value a database did not give us. Rendered as this, or left out of the view
# entirely -- never as str(None), which reads to a user as though None were the
# answer.
MISSING = "-"
NO_NAME = "(no name)"

COCONUT_COMPOUND = "https://coconut.naturalproducts.net/compounds/{identifier}"
CHEMBL_COMPOUND = "https://www.ebi.ac.uk/chembl/explore/compound/{chembl_id}"

# ChEMBL's standard_type for a screening readout, and the same literal as
# chain.SCREENING_TYPE, which classified the records this module reads.
# test_the_screening_type_literal_matches_the_chain_that_classified_it pins the
# two together, so the duplication cannot drift unnoticed.
SCREENING_TYPE = "Potency"
UNDECLARED = "undeclared"
ASSAY_CLASSES = ("quantified", "screening", UNDECLARED)

# Eight verdicts, strongest evidence first, with NO VERDICT last because it is
# not a result at all. Every string chain.verdict() can return is a key here;
# both readers look the gloss up by verdict string, and a missing entry renders
# as a bare label. The gloss is copy, which is why it lives here rather than
# beside the logic that chooses it. Nothing here says a compound will work as a
# drug; the strongest thing any of them says is "already investigated" or
# "worth investigating".
VERDICTS = {
    "APPROVED DRUG": "this exact structure is an approved drug",
    "MEASURED ACTIVITY, NOT A DRUG": "drug-like, with real measured activity, not developed",
    "SKELETON HAS MEASURED ACTIVITY": "the skeleton is active; this isomer is unverified",
    "PROBABLY AN ASSAY ARTIFACT": "looks active, but the evidence is the kind that misleads",
    "MEASURED, NOT ACTIVE": "it was measured and it was weak -- a result, not an absence",
    "PRECURSOR TO A KNOWN DRUG": "nothing measured on it; its skeleton family contains a drug",
    "NOTHING MEASURED": "absence of data, not absence of effect",
    "NO VERDICT": "a database did not answer -- an outage, not a finding",
}

# A compound that never reached ChEMBL. Not "nothing measured" and not an
# outage: this tool chose not to ask, and says so.
STATE_FILTERED_OUT = "not looked up (filtered out)"

DRUG_LIKENESS_HEADING = ("DRUG-LIKENESS (computed from structure, RDKit; says nothing about "
                         "activity)")
ACTIVITY_HEADING = "MEASURED ACTIVITY (ChEMBL, single-protein targets only)"

TABLE_TITLE = "SIDE BY SIDE  (two separate columns; they are never combined into one number)"
COLUMNS = {
    "compound": "compound",
    "identifier": "COCONUT id",
    "drug_likeness": "DRUG-LIKENESS: computed from structure",
    "chembl": "ChEMBL",
    "evidence": "evidence",
    "activity": "MEASURED ACTIVITY: ChEMBL, single proteins only",
    "verdict": "VERDICT",
}

# The one place a reader could mistake an ordering for a ranking, so both
# readers say that it is not one.
SORT_NOTE = ("rows are listed by the activity column only so that measured compounds come "
             "first; this is a sort order, not a score")
PHASE_NOTE = ("phase 4* means some form in the connectivity class is an approved drug -- NOT "
              "that this compound is one")
# Hard-wrapped for the terminal; the page joins them back into one paragraph.
VERDICT_PREAMBLE_LINES = (
    "No verdict says a compound will work as a drug. The strongest any of them says is",
    "'already investigated' or 'worth investigating'. Volume of records measures",
    "research attention, not efficacy.",
)
VERDICT_PREAMBLE = " ".join(VERDICT_PREAMBLE_LINES)

SHOW_TITLE = "WHERE THE NAMED COMPOUNDS LANDED"
UNRESOLVED_NAME = "PubChem could not resolve this name"
STEREO_WARNING = ("NO COCONUT ENTRY HAS THIS COMPOUND'S STEREOCHEMISTRY, so nothing below can "
                  "be attributed to this isomer; read it at skeleton level only.")
LEDGER_TITLE = "CALL LEDGER"
LEDGER_NO_CALLS = "no calls: this run read a committed result file. Use --refresh to fetch live."
LIVE_SOURCE = "fetched live just now"
FILE_SOURCE = "read from a committed result file; no API calls were made"


# ------------------------------------------------------------------ one compound
def label(c: dict) -> str:
    """What to call a compound. COCONUT's `name` is often a registry number and
    sometimes absent; the IUPAC name is the fallback, and "(no name)" is honest
    where there is neither."""
    return c.get("name") or c.get("iupac_name") or NO_NAME


def organisms_phrase(count: int | None) -> str:
    return "organism count not reported" if count is None else f"reported in {count} organisms"


def assay_class(record_type: str | None) -> str:
    """Which of the three evidence classes one activity record belongs to.

    Quantified, screening and undeclared are three different statements about
    what was measured. A standard_type ChEMBL left unset is undeclared: it is
    neither a screening campaign nor an assay built for the target, and nothing
    may promote it into either.
    """
    if record_type == SCREENING_TYPE:
        return "screening"
    if record_type is None:
        return UNDECLARED
    return "quantified"


def assay_type_text(record_type: str | None) -> str:
    """The assay type as a reader sees it. ChEMBL's own word is kept where there
    is one -- "Potency" is the database's label, not ours to rewrite -- and an
    unset one is named, not blanked."""
    return UNDECLARED if record_type is None else record_type


def phase_text(m: dict) -> str:
    """The ChEMBL development phase, starred when it is the connectivity class's
    and not this compound's.

    A class-level max_phase belongs to SOME form sharing the skeleton, not
    necessarily to this structure, so the two never render alike. See PHASE_NOTE.
    """
    phase = m.get("max_phase")
    if phase is None:
        return MISSING
    return f"{phase}*" if m.get("evidence_level") == "skeleton" else f"{phase}"


def counts_phrase(m: dict, width: int = 0) -> str:
    """The three counts of the activity column, as raw counts and never a score.

    `width` right-pads each count for the terminal's fixed columns; the page
    passes nothing and gets the sentence unpadded.
    """
    n = m.get("proteins_tested", 0)
    k = m.get("proteins_with_potency", 0)
    p = m.get("proteins_at_1uM_or_better", 0)
    return (f"{n:>{width}} proteins, {k:>{width}} with potency, "
            f"{p:>{width}} at <=1uM")


def strongest_phrase(m: dict) -> str:
    """The strongest record in the activity column, or "" when there is none.

    `m` may be a raw activity dict (`best`) or an activity view (`records`); both
    carry the same strongest record first.
    """
    records = m["records"] if "records" in m else m.get("best") or []
    if not records:
        return ""
    top = records[0]
    return f"best pChEMBL {top['pchembl']} {assay_type_text(top.get('type'))} {top['target']}"


def activity_summary(a: dict, width: int = 0) -> str:
    """The whole activity column for one compound, as one line.

    A state that is not "measured" renders as that state's own words and nothing
    else: no counts, because asserting counts where nobody looked is the defect
    this column exists to avoid.
    """
    if a["state"] != "measured":
        return a["state"]
    strongest = a.get("strongest") or strongest_phrase(a)
    return counts_phrase(a, width) + (f"; {strongest}" if strongest else "")


def class_range_line(m: dict) -> str | None:
    """The span of top potencies across a connectivity class, or None.

    Only ever a range: which isomer any one record refers to is unknown, so the
    span may not be read as one compound's potency.
    """
    span = [f["top_pchembl"] for f in m.get("forms") or [] if f.get("top_pchembl") is not None]
    if len(span) <= 1:
        return None
    return (f"top pChEMBL across the class ranges {min(span)} to {max(span)} "
            f"-- read as a range, not as one compound's potency")


def match_line(chembl: dict, m: dict) -> str:
    """How this compound was matched in ChEMBL, and what that costs in certainty."""
    return (f"match: {chembl['match']}  evidence level: {m.get('evidence_level') or MISSING}"
            + (f"   ({chembl['forms_in_chembl']} ChEMBL forms share this connectivity block; "
               f"stereochemistry NOT matched, so no single form is attributed)"
               if chembl.get("forms_in_chembl") else ""))


def function_line(text: str, limit: int | None = None) -> str:
    """A UniProt function annotation, labelled. `limit` clips it for the terminal."""
    return f"function: {text[:limit]}"


def chembl_url(chembl_id: str) -> str:
    return CHEMBL_COMPOUND.format(chembl_id=chembl_id)


def protein_view(accession: str, p: dict | None) -> dict:
    """One protein a record was measured against, or the fact that UniProt did
    not return it -- which is a gap in the citation, not a silent omission."""
    if not p:
        return {"accession": accession, "found": False, "function": None,
                "line": f"UniProt {accession} (not returned by UniProt)"}
    organism = p.get("organism") or MISSING
    reviewed = bool(p.get("reviewed"))
    return {
        "accession": accession,
        "found": True,
        "entry": p.get("entry") or MISSING,
        "name": p.get("name") or MISSING,
        "gene": p.get("gene") or MISSING,
        "organism": organism,
        "reviewed": reviewed,
        "record": p.get("record") or MISSING,
        "function": p.get("function") or None,
        "line": (f"UniProt {accession} {p.get('entry') or MISSING}  {p.get('name') or MISSING}"
                 f"  gene {p.get('gene') or MISSING}  [{organism}]"
                 f"{'  reviewed' if reviewed else ''}  {p.get('record') or MISSING}"),
    }


def record_view(b: dict, proteins: dict[str, dict] | None = None) -> dict:
    """One cited potency value: the number, the assay class it came from, the
    target, the organism, and the proteins behind it. A bare number cannot
    justify a verdict, so none of this is optional."""
    return {
        "pchembl": f"{b['pchembl']}",
        "type": assay_type_text(b.get("type")),
        "assay_class": assay_class(b.get("type")),
        "target": b.get("target") or MISSING,
        "organism": b.get("organism") or MISSING,
        "target_chembl_id": b.get("target_chembl_id") or MISSING,
        "form": b.get("form") or MISSING,
        "proteins": [protein_view(acc, (proteins or {}).get(acc))
                     for acc in b.get("uniprot") or []],
    }


def form_view(f: dict) -> dict:
    """One ChEMBL entry sharing this structure's connectivity block."""
    out = {
        "chembl_id": f["chembl_id"],
        "pref_name": f.get("pref_name") or MISSING,
        "max_phase": MISSING if f.get("max_phase") is None else f"{f['max_phase']}",
        "top_pchembl": MISSING if f.get("top_pchembl") is None else f"{f['top_pchembl']}",
        "url": chembl_url(f["chembl_id"]),
    }
    if f.get("first_approval") is not None:
        out["first_approval"] = f"{f['first_approval']}"
    for key in ("records_single_protein", "proteins_tested", "proteins_at_1uM_or_better"):
        if f.get(key) is not None:
            out[key] = f[key]
    return out


COUNT_KEYS = ("records_all", "records_single_protein", "proteins_tested",
              "proteins_with_potency", "proteins_at_1uM_or_better")


def activity_view(m: dict, chembl: dict | None = None,
                  proteins: dict[str, dict] | None = None) -> dict:
    """The measured-activity column for one compound.

    A count appears only where one was made: the two ChEMBL DID NOT ANSWER
    states carry no counts and no `aggregates` at all, and this view carries none
    either, because a zero there would claim we know nothing was found.
    """
    agg = m.get("aggregates")
    records = [record_view(b, proteins) for b in m.get("best") or []]
    a: dict = {
        "state": m["state"],
        "measured": m["state"] == "measured",
        "evidence_level": m.get("evidence_level") or MISSING,
        # False here means "not every potency value is a screening readout". It
        # is NOT a claim that anything was quantified: it is also False when
        # nothing carries a number at all, and when every record's assay class
        # is undeclared. The class comes from the records.
        "screening_only": m.get("screening_only"),
        "assay_class": records[0]["assay_class"] if records else MISSING,
        "assay_types": {k: agg["assay_types"].get(k, 0) for k in ASSAY_CLASSES} if agg else None,
        "records": records,
        "forms": [form_view(f) for f in m.get("forms") or []],
        "class_range": class_range_line(m),
        "match_line": match_line(chembl, m) if chembl else None,
        "records_line": None,
        "tested_line": None,
        "excluded_line": None,
    }
    for key in COUNT_KEYS:
        if key in m:
            a[key] = m[key]
    a["counts"] = counts_phrase(a) if a["measured"] else ""
    a["strongest"] = strongest_phrase(a)
    a["summary"] = activity_summary(a)
    if "records_all" in m:
        a["records_line"] = (f"{m['records_all']} activity records across "
                             f"{len(m.get('forms') or [])} form(s); "
                             f"{m['records_single_protein']} on single proteins")
        a["tested_line"] = (f"{m['proteins_tested']} proteins tested; "
                            f"{m['proteins_with_potency']} with a potency value; "
                            f"{m['proteins_at_1uM_or_better']} at 1 uM or better")
        a["excluded_line"] = (f"excluded from all counts: "
                              f"{m.get('excluded_target_types') or 'nothing'}")
    return a


def verdict_view(v: dict | None) -> dict | None:
    """One verdict with its gloss, its headline, and the lines underneath it.

    `caveats` travels beside `verdict` and `headline`, in the same dict, because
    a caveat qualifies the verdict: a reader who sees the verdict has to see the
    caveat in the same glance, not after a click.
    """
    if not v:
        return None
    return {"verdict": v["verdict"],
            "gloss": VERDICTS.get(v["verdict"], ""),
            "headline": v["headline"],
            "because": list(v.get("because") or []),
            "caveats": list(v.get("caveats") or [])}


def drug_likeness_view(d: dict) -> dict:
    """The structure column. Computed locally from the structure, and a separate
    claim from anything measured -- the two are never combined into one number,
    which is why there is no band or grade here."""
    out = {k: d[k] for k in ("mw", "logp", "hbd", "hba", "tpsa", "rot_bonds", "qed",
                             "lipinski_violations") if k in d}
    out["pains"] = list(d.get("pains") or [])
    out["pains_text"] = ", ".join(out["pains"]) or "none"
    out["caveat"] = "computed from structure, RDKit; says nothing about activity"
    return out


def compound_view(c: dict, proteins: dict[str, dict]) -> dict:
    """Everything either reader shows about one compound, as semantic strings.

    Unpadded and never truncated. The terminal clips the name to its 24-character
    column when it prints; a name clipped here would be data loss, and the page
    would show the clipped string -- one real name in this data is 357
    characters.
    """
    m = c.get("activity") or {"state": STATE_FILTERED_OUT}
    d = c.get("drug_likeness") or {}
    verdict = verdict_view(c.get("verdict"))
    out: dict = {
        "identifier": c["identifier"],
        "skeleton": c.get("skeleton") or c["identifier"].split(".")[0],
        "label": label(c),
        "organisms": organisms_phrase(c.get("organism_count")),
        "coconut_url": COCONUT_COMPOUND.format(identifier=c["identifier"]),
        "phase": phase_text(m),
        "drug_likeness": drug_likeness_view(d),
        "activity": activity_view(m, c.get("chembl"), proteins),
        "verdict": verdict,
        "attrs": {
            "verdict": verdict["verdict"] if verdict else MISSING,
            "evidence": m.get("evidence_level") or MISSING,
            "pains": "yes" if d.get("pains") else "no",
            "violations": (MISSING if d.get("lipinski_violations") is None
                           else f"{d['lipinski_violations']}"),
            "qed": MISSING if d.get("qed") is None else f"{d['qed']}",
            # The marker travels with the number, here too: a data attribute that
            # dropped the star would let a page say "phase 4" about a compound
            # whose connectivity class, not itself, holds the approved form.
            "phase": phase_text(m),
            # "yes" means ChEMBL holds records against single proteins: tested.
            # Not active, and not necessarily carrying a potency value.
            "measured": "yes" if m["state"] == "measured" else "no",
        },
    }
    for key in ("name", "iupac_name", "inchi_key", "smiles"):
        if c.get(key):
            out[key] = c[key]
    if c.get("dropped"):
        out["dropped"] = f"FILTERED OUT before ChEMBL: {c['dropped']}"
    return out


# -------------------------------------------------------------------- one plant
def sort_key(c: dict) -> tuple:
    """The row order: most proteins at 1 uM or better first, then most with a
    potency value, then by name. Each count defaults to -1 so that a compound
    nobody measured sorts below one measured at zero.

    An ordering, not a ranking -- see SORT_NOTE -- and unchanged from the
    terminal's original, which the render snapshot pins.
    """
    m = c.get("activity") or {}
    return (-m.get("proteins_at_1uM_or_better", -1),
            -m.get("proteins_with_potency", -1),
            label(c).lower())


def verdicts_title(top: int) -> str:
    return f"VERDICTS  top {top} rows"


def lookup_lines(hits: int, exact: int) -> list[str]:
    """What COCONUT holds for a name a reader asked about.

    The warning is not decoration: with no exact stereochemistry match, every
    number underneath belongs to the skeleton and to no single isomer.
    """
    lines = [f"COCONUT lists {hits} record(s) with this skeleton for the plant; "
             f"{exact} with exactly this stereochemistry"]
    if hits and not exact:
        lines.append(STEREO_WARNING)
    return lines


def pubchem_lookup_note(name: str) -> str:
    return (f"{name!r} was not resolved when this result was built; asking PubChem for its "
            f"InChIKey -- one call")


def listed_at(position: int, of: int) -> str:
    return f"listed at row {position} of {of}"


def _steps(result: dict) -> tuple[list[dict], dict]:
    """The step blocks in the order a reader reads them, and the filter block.

    Every block is (title, lines); the filter block carries rows instead,
    because its numbers sit in columns the terminal pads and the page does not.
    """
    s1, s2 = result["step1_gbif"], result["step2_coconut"]
    f, s3, s4 = result["filter"], result["step3_chembl"], result["step4_uniprot"]
    gbif = {
        "key": "gbif",
        "title": "STEP 1  GBIF     is this an accepted plant name?",
        "lines": [
            f"{s1['matched_name']}  status={s1['status']}  rank={s1['rank']}  "
            f"match={s1['match_type']} (confidence {s1['confidence']})  family={s1['family']}",
            f"accepted name: {s1['accepted_name']}   {s1['record']}",
        ],
    }
    coconut = {
        "key": "coconut",
        "title": "STEP 2  COCONUT  which compounds are reported in it?",
        "lines": [
            f"{s2['distinct']} distinct molecules; COCONUT reports {s2['total']} rows"
            f"{'' if s2['ok'] else '   INCOMPLETE'}",
            f"{s2['rows_fetched']} rows fetched over {s2['passes']} passes at "
            f"{s2['page_sizes']}; {s2['repeated_rows']} were repeats of a molecule already "
            f"returned",
            f"{s2['note']}",
            f"= {s2['skeletons']} skeletons once stereo variants of one structure are counted "
            f"together",
        ],
    }
    # Nothing is dropped silently: every reason, its count, and examples, with
    # the examples joined but NOT clipped -- the terminal clips its own line.
    filtered = {
        "key": "filter",
        "title": "FILTER  drop primary metabolites (local rules; nothing is dropped silently)",
        "lines": [],
        "dropped": [{"n": b["n"], "reason": reason, "examples": ", ".join(b["examples"])}
                    for reason, b in sorted(f["dropped_by_reason"].items(),
                                            key=lambda kv: -kv[1]["n"])],
        "survivors": {"n": f["survivors"],
                      "text": "SURVIVE and go on to drug-likeness and ChEMBL"},
        "buckets_line": ("organism-count distribution of all fetched: "
                         + "  ".join(f"{k}: {v}"
                                     for k, v in f["organism_count_buckets"].items())),
        "ubiquitous_threshold": f.get("ubiquitous_threshold"),
    }
    rdkit = {
        "key": "rdkit",
        "title": f"RDKIT   drug-likeness computed for {f['survivors']} survivors "
                 f"(local, no calls)",
        "lines": [],
    }
    chembl = {
        "key": "chembl",
        "title": "STEP 3  ChEMBL   what has each survivor been tested against?",
        "lines": [
            f"match to ChEMBL: {s3['match']}",
            f"{s3['forms']} ChEMBL forms in all; a connectivity class keeps every form, so no "
            f"isomer is guessed",
            f"activity state:  {s3['activity_state']}",
            f"distinct targets seen: {s3['targets_seen']}, by type: {s3['targets_by_type']}",
        ],
    }
    uniprot = {
        "key": "uniprot",
        "title": "STEP 4  UniProt  what are those proteins, exactly?",
        "lines": [
            f"{s4['asked_about']} accessions on SINGLE PROTEIN targets asked about; "
            f"{s4['returned']} returned"
            + (f"; {s4['asked_about'] - s4['returned']} NOT RESOLVED (obsolete or merged)"
               if s4["returned"] < s4["asked_about"] else ""),
            f"reviewed (SwissProt): {s4['reviewed']}; with a function annotation: "
            f"{s4['with_function']}; with Reactome pathways: {s4['with_reactome']}",
            f"organisms the proteins come from: {s4['organisms']}",
            "(human and non-human targets are counted separately nowhere yet -- a rat PDE10A "
            "measurement is not a human result)",
        ],
    }
    return [gbif, coconut, filtered, rdkit, chembl, uniprot], filtered


def _ledger(result: dict, live: bool) -> dict:
    """Which calls were made, or that none were. Provenance, not decoration."""
    return {
        "title": LEDGER_TITLE,
        "note": None if live else LEDGER_NO_CALLS,
        "entries": [{"step": e["step"], "database": e["database"],
                     "text": f"{e['succeeded']}/{e['calls']} succeeded"
                             + (f", {e['skipped']} SKIPPED because the service was down"
                                if e["skipped"] else "")}
                    for e in result["calls"]],
    }


def plant_view(result: dict, live: bool = False) -> dict:
    """Everything either reader shows about one plant's result.

    `rows` holds one `compound_view` per survivor, in the terminal's own order
    (see `sort_key`). `live` only changes what the view says about provenance:
    where the answers came from is part of the result, so neither reader may
    imply a live call that did not happen.
    """
    steps, filtered = _steps(result)
    survivors = [c for c in result["compounds"] if "dropped" not in c]
    proteins = result.get("proteins") or {}
    rows = [compound_view(c, proteins) for c in sorted(survivors, key=sort_key)]
    source = LIVE_SOURCE if live else FILE_SOURCE
    return {
        "header": {
            "query": result["query"],
            "retrieved": result["retrieved"],
            "source": source,
            "provenance": f"{source}   (databases answered on {result['retrieved']})",
        },
        "steps": steps,
        "filtered": filtered,
        "table": {"title": TABLE_TITLE, "columns": COLUMNS},
        "rows": rows,
        "sort_note": SORT_NOTE,
        "phase_note": PHASE_NOTE,
        "verdicts": {
            "preamble": list(VERDICT_PREAMBLE_LINES),
            "paragraph": VERDICT_PREAMBLE,
            "tally_line": (f"across all {len(survivors)} survivors: "
                           f"{result['verdict_tally']}"),
        },
        "ledger": _ledger(result, live),
    }
