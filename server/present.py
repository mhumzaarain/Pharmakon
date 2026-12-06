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

# ChEMBL's standard_type for a screening readout: the value measured_activity()
# classifies records by, and the word printed beside such a record. One
# definition, which chain.py imports as chain.SCREENING_TYPE -- a screening
# readout is weaker evidence than a developed assay, and the two places that say
# so must not be able to disagree about which records those are.
SCREENING_TYPE = "Potency"
UNDECLARED = "undeclared"

# ChEMBL's max_phase sentinel for a compound it holds clinical development for
# without stating which phase. Kept apart from a missing phase on purpose: see
# phase_value_text.
UNSTATED_PHASE = -1.0
PHASE_UNSTATED = "?"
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

# Every headline is one sentence: the verdict in words, an em dash, then the
# numbers that triggered it. chain.verdict() builds them and the result file
# stores them; the dash lives here because it is punctuation in copy, and because
# `caveats_beside` matches on it.
DASH = "—"  # em dash, written as an escape so this source stays ASCII

# The four kinds of nothing, classified ONCE, as matched pairs.
#
# Three rounds of review found the same defect three times -- a lead clause
# claiming "no data" printed beside a caveat saying somebody had looked -- because
# the lead and the caveat each branched over `state` on their own, so nothing made
# them agree and every fix only narrowed the window for the next disagreement.
# They are one lookup now: one state in, a matched (lead, caveat) out, declared on
# adjacent lines so a reader checks them against each other by eye and an editor
# cannot change one without seeing the other.
#
# chain._no_data_sentences reads this table to build a headline and its caveat;
# `caveats_beside` reads the same table to keep the pair from printing twice.
#
# The distinctions the pairs keep, none of which is "no activity":
#   measured            somebody looked, and no record reports a number
#   no ChEMBL record    nobody has looked: the structure is not in the database
#   nothing measured    it is registered in the database and nobody has assayed it
#   records exist...    somebody looked, but only at targets THIS TOOL excludes,
#                       which is a fact about our filter, not about the world --
#                       so it is disclosed rather than reported as an absence
NO_DATA_SENTENCES: dict[str, tuple[str, str]] = {
    "measured": (
        "Tested, with no number reported",
        "a missing number is not absence of effect: somebody looked, and no record "
        "reports a potency value"),
    "no ChEMBL record": (
        "No data, which is not the same as no activity",
        "absence of data, not absence of effect: nobody has looked"),
    "in ChEMBL, nothing measured": (
        "No data, which is not the same as no activity",
        "absence of data, not absence of effect: the structure is registered in ChEMBL "
        "and nobody has assayed it"),
    "records exist, none on a single protein": (
        "Tested, but only against targets this tool does not count",
        "not absence of effect: the records ChEMBL holds are against targets that are "
        "not single proteins, which this tool does not count"),
}

# Each paired caveat, keyed by its own text, with the lead clause it was written
# as the partner of. Derived from the table above and never written out, so a
# fifth pair declared there is covered here without being mentioned here.
PAIRED_CAVEAT_LEADS = {caveat: lead for lead, caveat in NO_DATA_SENTENCES.values()}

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
              "that this compound is one; phase ? means ChEMBL records development whose phase "
              "it does not state, which is not the same as the - of nothing recorded")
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


def counts_prose(counts: dict, separator: str = ", ", empty: str = "nothing") -> str:
    """A count-by-name tally as prose: "734 ORGANISM, 120 UNCHECKED, 85 ADMET".

    Never `str(dict)`. A Python dict repr printed at a reader is the same defect
    as a bare None: it is the shape of our storage leaking out where a sentence
    belongs, and on the page it would be literal Python syntax inside the markup.

    Largest first, then by name, so the line is deterministic whatever order the
    Counter that built it happened to have. `separator` is "; " where a name may
    itself contain a comma, as the verdict strings do.
    """
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return separator.join(f"{n} {name}" for name, n in items) or empty


def number_list(values, final: str = " and ") -> str:
    """A sequence of numbers as prose: "100, 99, 90, 80, 75, 60 and 1".

    In the order given, because the order is the fact: those are the page sizes
    the sweeps were made at, in the order they were made. Sorting them would
    report a different run. Like counts_prose, it exists so that no `str(list)`
    reaches a reader.
    """
    nums = [f"{v}" for v in values]
    if len(nums) <= 1:
        return "".join(nums)
    return ", ".join(nums[:-1]) + final + nums[-1]


def pchembl_text(value) -> str:
    """One pChEMBL value, or the marker for a form that carries none. Never None."""
    return MISSING if value is None else f"{value}"


def phase_value_text(phase) -> str:
    """One ChEMBL max_phase as a reader sees it.

        None    "-"   ChEMBL records no clinical development for this structure
        -1.0    "?"   ChEMBL records development and does not state the phase
        else    the number

    A negative development phase does not exist: -1.0 is ChEMBL's sentinel, and
    printing it is printing a flag wearing a number's clothes. The two markers
    stay apart because they are different claims -- nothing recorded is not the
    same as recorded without a phase -- and neither is a measurement.
    """
    if phase is None:
        return MISSING
    if float(phase) == UNSTATED_PHASE:
        return PHASE_UNSTATED
    return f"{phase}"


def phase_text(m: dict) -> str:
    """The ChEMBL development phase, starred when it is the connectivity class's
    and not this compound's.

    A class-level max_phase belongs to SOME form sharing the skeleton, not
    necessarily to this structure, so the two never render alike. See PHASE_NOTE.
    """
    text = phase_value_text(m.get("max_phase"))
    if text == MISSING:
        return text
    return f"{text}*" if m.get("evidence_level") == "skeleton" else text


def per_form_clause(forms: list) -> str:
    """The per-form summary a skeleton verdict carries in `because`.

    chain.verdict() composes this into the result file, and both readers print it
    from there, so it is copy and it is built here: it used to interpolate a form
    with no potency value as "top pChEMBL None".
    """
    return "per form: " + "; ".join(
        f"{f['chembl_id']}{'/' + f['pref_name'] if f.get('pref_name') else ''} "
        f"top pChEMBL {pchembl_text(f.get('top_pchembl'))}" for f in forms)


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
    """One ChEMBL entry sharing this structure's connectivity block.

    A field ChEMBL left unset reads "-", never "None". `max_phase` especially:
    printed as "None" it looks like a measurement whose value is None, when what
    it means is that ChEMBL records no development phase for this form -- and no
    data, no activity and an outage being three separate claims is the rule this
    whole tool is built around.

    `answered` is False for a form stored on an outage path, which carries an id
    and a name and no counts at all; a zero there would be a count we never made.
    """
    out = {
        "chembl_id": f["chembl_id"],
        "pref_name": f.get("pref_name") or MISSING,
        "max_phase": phase_value_text(f.get("max_phase")),
        "answered": "top_pchembl" in f,
        "top_pchembl": pchembl_text(f.get("top_pchembl")),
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
    # The raw phase, for sorting and filtering, and only when there is one. The
    # number a reader sees is phase_text's, which never prints ChEMBL's -1.0
    # sentinel as though it were a phase.
    if m.get("max_phase") is not None:
        a["max_phase"] = m["max_phase"]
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
        # The counts stay available as data beside the sentence, so that neither
        # reader has to parse prose back into numbers.
        a["excluded_target_types"] = dict(m.get("excluded_target_types") or {})
        a["excluded_line"] = (f"excluded from all counts: "
                              f"{counts_prose(a['excluded_target_types'])}")
    return a


def caveats_beside(v: dict) -> list[str]:
    """The caveats to render beside this verdict's headline: all of them, except
    the one the headline itself already states.

    Every caveat qualifies the verdict, so every caveat belongs beside it, on
    every row -- a headline shown without its qualifier is the failure the rule
    exists to prevent, and "NOT a new lead: this family already contains an
    approved drug" is exactly the sentence that would go missing.

    The single exception is structural, not editorial. NO_DATA_SENTENCES holds
    matched (lead, caveat) pairs, and chain.verdict() opens a NOTHING MEASURED
    headline with the lead -- so for those compounds the headline and its caveat
    are two halves of one classification and the lead has already said it:

        No data, which is not the same as no activity -- this structure is not
        in ChEMBL, so nothing has been measured on it.
        caveat: absence of data, not absence of effect: nobody has looked

    Dropped per CAVEAT, never per row, and only when that caveat's own partner
    lead opens this headline. A compound carrying a paired caveat beside any
    other lead keeps it, and a NOTHING MEASURED compound that also carries a
    family mark or an isomer caveat still shows those: no poppy compound is in
    that position today, but Task 6 made the combination reachable, and a
    per-row rule would hide the first one that appears.
    """
    kept = []
    for caveat in v.get("caveats") or []:
        lead = PAIRED_CAVEAT_LEADS.get(caveat)
        if lead is not None and v["headline"].startswith(f"{lead} {DASH}"):
            continue
        kept.append(caveat)
    return kept


def verdict_view(v: dict | None) -> dict | None:
    """One verdict with its gloss, its headline, and the lines underneath it.

    `caveats` travels beside `verdict` and `headline`, in the same dict, because
    a caveat qualifies the verdict: a reader who sees the verdict has to see the
    caveat in the same glance, not after a click. `caveats_beside` is that same
    list with the headline's own restatement of itself removed -- it is what
    both readers print next to the headline; `caveats` stays complete, for
    anything that shows a verdict without one.
    """
    if not v:
        return None
    return {"verdict": v["verdict"],
            "gloss": VERDICTS.get(v["verdict"], ""),
            "headline": v["headline"],
            "because": list(v.get("because") or []),
            "caveats": list(v.get("caveats") or []),
            "caveats_beside": caveats_beside(v)}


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


def _organism_remainder(s4: dict) -> int:
    """How many returned proteins the stored organism tally does not account for.

    `step4_uniprot["organisms"]` keeps the commonest few, so the counts in it sum
    to less than the proteins UniProt returned. The difference is exact and the
    only honest thing to do with it is say it: a truncated distribution that does
    not disclose its own truncation reads as complete.
    """
    return max(0, (s4.get("returned") or 0) - sum((s4.get("organisms") or {}).values()))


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
            f"{s2['rows_fetched']} rows fetched over {s2['passes']} passes at page sizes "
            f"{number_list(s2['page_sizes'])}; {s2['repeated_rows']} were repeats of a "
            f"molecule already returned",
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
            f"match to ChEMBL: {counts_prose(s3['match'])}",
            f"{s3['forms']} ChEMBL forms in all; a connectivity class keeps every form, so no "
            f"isomer is guessed",
            # "; ", because two of the four states hold a comma: this line is the
            # tally of the exact partition NO_DATA_SENTENCES is built on, and a
            # reader has to be able to see where one state ends and the next
            # begins.
            f"activity state:  {counts_prose(s3['activity_state'], separator='; ')}",
            f"distinct targets seen: {s3['targets_seen']}, by type: "
            f"{counts_prose(s3['targets_by_type'])}",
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
            # Which species a measurement came from is evidence about what the
            # number means: 310 human and 45 rat is a different claim from the
            # reverse, which is why the schema counts them apart. It does not
            # belong behind Python syntax -- and the stored tally is the
            # commonest few, so the proteins it leaves out are counted and
            # disclosed rather than left to look like nothing.
            f"organisms the proteins come from: {counts_prose(s4['organisms'])}"
            + (f", and {_organism_remainder(s4)} more proteins from organisms not listed "
               f"(the {len(s4['organisms'])} commonest are shown)"
               if _organism_remainder(s4) else ""),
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
            # "; " and not ", ": two verdict strings contain a comma of their own
            # ("MEASURED ACTIVITY, NOT A DRUG"), and a reader counting items in
            # the line must not have to guess which commas are separators.
            "tally": dict(result["verdict_tally"]),
            "tally_line": (f"across all {len(survivors)} survivors: "
                           f"{counts_prose(result['verdict_tally'], separator='; ')}"),
        },
        "ledger": _ledger(result, live),
    }
