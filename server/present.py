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

import http

# A value a database did not give us. Rendered as this, or left out of the view
# entirely -- never as str(None), which reads to a user as though None were the
# answer.
MISSING = "-"
NO_NAME = "(no name)"

COCONUT_COMPOUND = "https://coconut.naturalproducts.net/compounds/{identifier}"
CHEMBL_COMPOUND = "https://www.ebi.ac.uk/chembl/explore/compound/{chembl_id}"

# This site's own two addresses. A URL is a composed string like any other, so
# it is composed here: a template joining a slug to an identifier would be a
# second place a link could be built, and the template guard would have to allow
# string arithmetic to let it happen at all.
PLANT_PAGE = "/plant/{plant}"
COMPOUND_PAGE = "/plant/{plant}/{identifier}"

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
#
# Review I5. A gloss is PER-ROW copy: the templates render it immediately above
# that row's own headline, so it may not say anything the headline beneath it
# contradicts. Two of them did.
#
#   NOTHING MEASURED read "absence of data, not absence of effect", which is
#   near-verbatim the NO_DATA_SENTENCES caveat for `no ChEMBL record` ALONE,
#   applied to all four of the states that verdict covers. On 65 poppy and 44
#   foxglove rows it sat above a headline saying something WAS tested -- and
#   `caveats_beside` correctly suppresses the accurate state-specific caveat on
#   every NOTHING MEASURED row, so the generic gloss was the only interpretive
#   sentence left beside the verdict.
#
#   PRECURSOR TO A KNOWN DRUG read "nothing measured on it", which rendered on 7
#   of its 8 rows across both plants, all of which were tested.
#
# Both now say what is true of every state the verdict covers: nothing was
# QUANTIFIED. That is the distinction the verdict strings themselves keep -- see
# chain.verdict's tested / quantified / potent split -- and the "not absence of
# effect" half, which is the load-bearing half, is kept in both.
#
# Schema 3 is the split that comment anticipated: NOTHING MEASURED became two
# verdicts by drug-likeness, and the per-row `no_potency_reason` carries which of
# the four kinds of nothing a row is, so no gloss may claim "never tested".
VERDICTS = {
    "APPROVED DRUG": "this exact structure is an approved drug",
    "MEASURED ACTIVITY, NOT A DRUG": "drug-like, with real measured activity, not developed",
    "SKELETON HAS MEASURED ACTIVITY": "the skeleton is active; this isomer is unverified",
    "PROBABLY AN ASSAY ARTIFACT": "looks active, but the evidence is the kind that misleads",
    "MEASURED, NOT ACTIVE": "it was measured and it was weak -- a result, not an absence",
    "PRECURSOR TO A KNOWN DRUG": "nothing quantified on it; its skeleton family contains a drug",
    "NO POTENCY MEASURED, DRUG-LIKE":
        "drug-shaped, with no single-protein potency value on record — not absence of effect",
    "NO POTENCY MEASURED, NOT DRUG-LIKE":
        "no single-protein potency value on record — not absence of effect, but the shape "
        "is not promising",
    "NO VERDICT": "a database did not answer -- an outage, not a finding",
}

# Every headline is one sentence: the verdict in words, an em dash, then the
# numbers that triggered it. chain.verdict() builds them and the result file
# stores them; the dash lives here because it is punctuation in copy, and because
# `caveats_beside` matches on it.
DASH = "—"  # em dash, written as an escape so this source stays ASCII

# An outage names the service that actually failed.
#
# Foxglove, the first plant fetched live, is where this mattered: UniChem
# returned nine HTTP 500s on its connectivity lookups, ChEMBL answered every
# call it was given, and all nine rows nonetheless said "ChEMBL did not answer".
# Reporting an outage rather than an absence was right; naming a service that
# worked is a false provenance claim, and provenance is most of what this tool
# offers. So the sentence is built from the database that refused, in one place,
# and read back from the same marker.
#
# `is_outage` matches the marker rather than a whole string because the state
# also carries the parenthetical, and because a result file written before this
# change says "ChEMBL DID NOT ANSWER (unknown, not 'nothing measured')" -- which
# still matches, still reads as an outage, and still carries no `aggregates`.
OUTAGE_MARKER = " DID NOT ANSWER"


def outage_state(database: str) -> str:
    """The activity state for "we asked this database and it did not answer"."""
    return f"{database}{OUTAGE_MARKER} (unknown, not 'nothing measured')"


def is_outage(state: str) -> bool:
    """Whether an activity state means a database did not answer.

    The one test for the outage path, used by chain.verdict, the views and the
    aggregates invariant alike, so none of them can come to disagree about what
    counts as an outage.
    """
    return OUTAGE_MARKER in state


def outage_database(state: str) -> str:
    """Which database did not answer, from the state itself.

    Read from the state and not stored beside it: two copies of one fact is how
    they come to disagree, and the state is what both readers already carry.
    """
    return state.split(OUTAGE_MARKER)[0] or "a database"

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

# The same four kinds of nothing, as a few words per row rather than a sentence:
# the per-row reason a NO POTENCY MEASURED verdict has no potency. Keyed on
# exactly the same `activity["state"]` values as the table above, which a test
# asserts, so the two can never drift apart on keys; it is deliberately here,
# next to them, because a reader reads one of each on the same row.
# chain.no_potency_reason reads this table, and chain.py re-exports it.
#
# Every row keeps its scope. `no ChEMBL record` is the state with the WEAKEST
# evidence of all four -- one database does not hold the structure -- and a bare
# "never tested" would be the strongest claim of the four: it says nobody
# anywhere has ever tested the compound, which this tool has not established and
# cannot. Absence from ChEMBL is not absence from the world, and the caveat
# printed on the same row already says "absence of data, not absence of effect".
# 175 of the 287 committed no-potency rows (93 poppy, 82 foxglove) are this one
# state, so the unscoped version was the most-printed sentence in both files.
#
# The spec's own table at spec:195 specified the bare string and was amended
# with this change: the spec's governing rule -- never claim an absence the tool
# has not established -- outranks its own illustrative copy, and spec:200
# already forbids the section heading from saying "never tested".
NO_POTENCY_REASONS: dict[str, str] = {
    "no ChEMBL record": "not in ChEMBL — never tested there",
    "in ChEMBL, nothing measured": "in ChEMBL, never tested",
    "measured": "tested, no potency number recorded",
    "records exist, none on a single protein":
        "tested, but never against a single named protein",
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
# Which table columns each heading group spans, and the whole width.
#
# Review I7a. plant.html held colspan="2", "5", "3" and "10" by hand, duplicating
# len(DRUG_LIKENESS_COLUMNS); chain.py:1300-1303 derives the terminal's column
# width from the same constant by arithmetic, explicitly so that no number is
# kept in step by hand, and the page did not. Add or drop one drug-likeness
# column and the two column-group headings spanned the wrong cells, which
# silently breaks the visible seam that stops "computed from structure" and
# "measured activity" reading as one block -- and `grep colspan tests/` returned
# nothing. The template places these; it computes none of them.
COMPOUND_COLUMNS = ("compound", "identifier")
ACTIVITY_COLUMNS = ("chembl", "evidence", "activity")


def column_spans(fields=None) -> dict[str, int]:
    """The three group widths and their total, from the column tuples themselves."""
    structure = len(DRUG_LIKENESS_COLUMNS if fields is None else fields)
    spans = {"compound": len(COMPOUND_COLUMNS), "structure": structure,
             "measured": len(ACTIVITY_COLUMNS)}
    return spans | {"all": sum(spans.values())}


# The drop-reasons table's columns, in order. Its survivors row puts the count in
# the first cell and one sentence across the rest, and that "rest" was a
# hand-written colspan="2" too.
DROPPED_COLUMNS = ("dropped_n", "dropped_reason", "dropped_examples")


def dropped_spans() -> dict[str, int]:
    return {"all": len(DROPPED_COLUMNS), "rest": len(DROPPED_COLUMNS) - 1}

# The one place a reader could mistake an ordering for a ranking, so both
# readers say that it is not one.
# The second clause is a disclosure and not a fix. The order is by two counts,
# and those counts do not mean the same thing from row to row: on a skeleton row
# they are the connectivity class's, pooled over every ChEMBL form that shares
# the skeleton, and on a compound row they are that compound's own. In this
# plant's data the top row is one of those -- 143-70-4, whose 17 proteins at
# 1 uM or better are six forms' union, above morphine's 16, which are morphine's.
# Re-ranking to make the numbers comparable would mean inventing a weighting
# between class evidence and compound evidence, which is the single invented
# number this tool exists without. So the row order stays as it is and says what
# it is: anybody comparing two rows is told what the two numbers are counts of.
SORT_NOTE = ("rows are listed by the activity column only so that measured compounds come "
             "first; this is a sort order, not a score -- and the counts it orders by are not "
             "all counts of the same thing: a skeleton row's are the whole connectivity "
             "class's, pooled across the ChEMBL forms sharing that skeleton, while a compound "
             "row's are that compound's own, so a skeleton row can sit above a compound "
             "measured in its own right")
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


# ------------------------------------------------------------------ agreement
# One rule for every count a reader sees, because "1 proteins" in the middle of
# a careful claim about how much evidence exists is a reason to doubt the care
# taken everywhere else, including in the parts a reader cannot check.
#
# A rule first and not a table of nouns: a table is the list of words somebody
# remembered, and the next count interpolated beside an unlisted one reads
# "1 forms" again. `plural=` overrides the rule for a word that does not follow
# it, at the one call site that needs it.
#
# But the rule alone said "specieses", and `species` is the word GBIF answers
# this tool's first question with -- a rule that is wrong on a word the domain
# uses every run is worse than a lookup, because it fails in the one place a
# reader is sure to look. So: the irregulars this vocabulary actually contains,
# then the rule. Latin and Greek nouns are most of them, which is what naming a
# plant, a rank, a target or a measurement in English tends to mean.
_SIBILANT = ("s", "x", "z", "ch", "sh")
_VOWELS = "aeiou"
# Same word in both numbers. "1 species" and "3 species" are both correct, and
# no rule derives that from the spelling.
_SAME_IN_BOTH = frozenset({"species", "series"})
# Nouns whose plural no rule here derives. Only nouns: a verb is pluralised by
# the rule alone, so that an entry like index -> indices can never turn
# "1 record indexes" into "1 record indices".
_IRREGULAR_NOUNS = {
    "genus": "genera", "taxon": "taxa", "criterion": "criteria",
    "phenomenon": "phenomena", "datum": "data", "leaf": "leaves", "half": "halves",
    "index": "indices", "matrix": "matrices", "appendix": "appendices",
    "nucleus": "nuclei", "locus": "loci", "alga": "algae", "larva": "larvae",
    "maximum": "maxima", "minimum": "minima", "child": "children", "foot": "feet",
}
# Verbs are passed in the form that follows a plural subject ("share", "are"),
# because that is the form the sentence is written in; this is what the singular
# of each irregular looks like.
_IRREGULAR_VERBS = {"are": "is", "have": "has", "were": "was", "do": "does", "go": "goes"}


def _plural(word: str) -> str:
    """The plural of one English word, by rule. Nouns go through _plural_noun."""
    if word.endswith(_SIBILANT):
        return word + "es"
    if word.endswith("y") and word[-2:-1].lower() not in _VOWELS:
        return word[:-1] + "ies"
    return word + "s"


def _plural_noun(word: str) -> str:
    """The plural of one noun: the irregulars, then the rule."""
    low = word.lower()
    if low in _SAME_IN_BOTH:
        return word
    if low in _IRREGULAR_NOUNS:
        p = _IRREGULAR_NOUNS[low]
        return p.capitalize() if word[:1].isupper() else p
    # -sis -> -ses is a rule and not a list: analysis, basis, hypothesis,
    # diagnosis, synthesis all follow it, and so does the next one.
    if low.endswith("sis"):
        return word[:-2] + "es"
    return _plural(word)


def _plural_phrase(noun: str) -> str:
    """The plural of a noun phrase: "single protein" -> "single proteins"."""
    head, _, last = noun.rpartition(" ")
    return f"{head} {_plural_noun(last)}" if head else _plural_noun(last)


def agree(n: int, noun: str, verb: str = "", width: int = 0, plural: str | None = None) -> str:
    """A count, its noun and optionally its verb, made to agree with it.

        agree(1, "protein")                  "1 protein"
        agree(48, "protein")                 "48 proteins"
        agree(1, "ChEMBL form", "share")     "1 ChEMBL form shares"
        agree(6, "ChEMBL form", "share")     "6 ChEMBL forms share"
        agree(3, "species")                  "3 species"
        agree(2, "genus")                    "2 genera"

    `width` right-pads the number for the terminal's fixed columns, as
    `counts_phrase` does; the page passes nothing. `verb` is given in its plural
    form, which is how the sentence around it is written.

    Every place a count meets a word goes through this, including the places
    where the count cannot be 1 today: "cannot be 1 today" is a property of one
    plant's data, and the next plant is not bound by it.
    """
    word = noun if n == 1 else (plural or _plural_phrase(noun))
    # Unpadded unless a width is asked for, so that a count a caller read out of
    # a result file as None still reaches the repr guard as the word "None"
    # rather than raising here: a missing count is that guard's business, and
    # this function must not be the thing that hides it or the thing that
    # invents a zero in its place.
    counted = f"{n:>{width}} {word}" if width else f"{n} {word}"
    return f"{counted} {_verb_for(n, verb)}" if verb else counted


def _verb_for(n: int, verb: str) -> str:
    return _IRREGULAR_VERBS.get(verb, _plural(verb)) if n == 1 else verb


# ------------------------------------------------------------------ one compound
def label(c: dict) -> str:
    """What to call a compound. COCONUT's `name` is often a registry number and
    sometimes absent; the IUPAC name is the fallback, and "(no name)" is honest
    where there is neither."""
    return c.get("name") or c.get("iupac_name") or NO_NAME


def organisms_phrase(count: int | None) -> str:
    return ("organism count not reported" if count is None
            else f"reported in {agree(count, 'organism')}")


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


def assay_types_line(assay_types: dict | None) -> str | None:
    """How many counted records declared each of the three assay classes.

    All three classes, every time, zeros included, and in ASSAY_CLASSES' own
    order rather than largest-first: "0 quantified" is the fact that stops a
    reader assuming the undeclared records were quantified, and a tally that
    silently dropped its zeros would read as though the class had not been
    considered. None where ChEMBL did not answer -- there is nothing to classify
    and a row of zeros there would be a count we never made.
    """
    if not assay_types:
        return None
    return "records by what the assay declared: " + ", ".join(
        f"{assay_types.get(k, 0)} {k}" for k in ASSAY_CLASSES)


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
    return (f"{agree(n, 'protein', width=width)}, {k:>{width}} with potency, "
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
            + (f"   ({agree(chembl['forms_in_chembl'], 'ChEMBL form', 'share')} this "
               f"connectivity block; stereochemistry NOT matched, so no single form is "
               f"attributed)"
               if chembl.get("forms_in_chembl") else ""))


def function_line(text: str, limit: int | None = None) -> str:
    """A UniProt function annotation, labelled. `limit` clips it for the terminal."""
    return f"function: {text[:limit]}"


def chembl_url(chembl_id: str) -> str:
    return CHEMBL_COMPOUND.format(chembl_id=chembl_id)


def plant_url(plant: str) -> str:
    return PLANT_PAGE.format(plant=plant)


def compound_url(plant: str, identifier: str) -> str:
    """One compound's own page, under the plant whose result holds it.

    `plant` is the slug the request came in on, not a name slugified here: the
    page a reader is already looking at is the only honest parent for this link,
    and re-deriving it from `result["query"]` would be a second answer to a
    question the request has already settled.
    """
    return COMPOUND_PAGE.format(plant=plant, identifier=identifier)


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
        # The labelled annotation, unclipped: the terminal passes its own limit
        # to function_line, the page places this one and lets CSS wrap it.
        "function_line": function_line(p["function"]) if p.get("function") else None,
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


# One ChEMBL form's values, labelled, in the order a reader reads them. The
# page iterates this instead of asking each field whether it exists, so a field
# ChEMBL did not answer for is absent from the list rather than rendered as a
# blank or as "-".
FORM_FIELDS = (("pref_name", "name"), ("max_phase", "max phase"),
               ("first_approval", "first approved"), ("top_pchembl", "top pChEMBL"),
               ("records_single_protein", "records on single proteins"),
               ("proteins_tested", "proteins tested"),
               ("proteins_at_1uM_or_better", "at 1 uM or better"))
# What is left of that list for a form stored on an outage path: an id, a name
# and a phase, and no counts at all. "-" would say ChEMBL recorded nothing; the
# truth is that we never got an answer, which the page states in its own words.
FORM_FIELDS_UNANSWERED = FORM_FIELDS[:3]


def form_cells(out: dict) -> list[dict]:
    """A form view's labelled values, and only the ones there is an answer for."""
    fields = FORM_FIELDS if out["answered"] else FORM_FIELDS_UNANSWERED
    return [{"key": k, "heading": h, "text": value_text(out[k])}
            for k, h in fields if k in out]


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
    out["cells"] = form_cells(out)
    # The one sentence the terminal prints about a form. It was composed in
    # chain.detail() until the agreement sweep found "1 proteins" in it eight
    # times: a count meeting a noun is a claim, so it is built here, where the
    # sweep in tests/test_present.py can see it.
    out["counts_line"] = ("" if not out["answered"] else
                          f"top pChEMBL {out['top_pchembl']}  "
                          f"{agree(out.get('proteins_tested'), 'protein')}, "
                          f"{out.get('proteins_at_1uM_or_better')} at <=1uM")
    return out


COUNT_KEYS = ("records_all", "records_single_protein", "proteins_tested",
              "proteins_with_potency", "proteins_at_1uM_or_better")


def records_shown_line(a: dict) -> str | None:
    """How much of the evidence a reader is actually looking at.

    `best` is the ten strongest records, one per protein (chain.measured_activity
    keeps `ranked[:10]`), and ten cited records under a heading read as all of
    them unless the page says what they are ten of. Morphine's ten are ten of 19
    proteins carrying a potency value, drawn from 584 records on single-protein
    targets: a number that looks complete and is not is the defect this whole
    tool is written against, so the disclosure carries both of the counts a
    reader needs in order to see the shape of what is not shown.

    Both counts always, even where nothing is being left out: a line that
    appeared only when records were hidden would make its own absence the signal,
    and a reader cannot see an absence.

    None where there is nothing to disclose -- no cited records, or no counts
    made at all (the two outage states, where a database did not answer), where any number here
    would be one we never counted.
    """
    shown = len(a["records"])
    if not shown or "proteins_with_potency" not in a or "records_single_protein" not in a:
        return None
    return (f"showing the strongest record for each of {agree(shown, 'protein')}; "
            f"{agree(a['proteins_with_potency'], 'protein', 'carry')} a potency value, and "
            f"{agree(a['records_single_protein'], 'record', 'exist')} on single-protein "
            f"targets in all")


def activity_view(m: dict, chembl: dict | None = None,
                  proteins: dict[str, dict] | None = None) -> dict:
    """The measured-activity column for one compound.

    A count appears only where one was made: the two outage states carry no
    counts and no `aggregates` at all, and this view carries none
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
    a["assay_types_line"] = assay_types_line(a["assay_types"])
    a["counts"] = counts_phrase(a) if a["measured"] else ""
    a["strongest"] = strongest_phrase(a)
    a["summary"] = activity_summary(a)
    if "records_all" in m:
        # "{k} on single proteins" elided the noun the count belongs to, and the
        # plural left standing next to it was the target class, so a compound
        # with one record read "1 on single proteins". "of them" is the noun.
        a["records_line"] = (f"{agree(m['records_all'], 'activity record')} across "
                             f"{agree(len(m.get('forms') or []), 'form')}; "
                             f"{m['records_single_protein']} of them on single-protein targets")
        a["tested_line"] = (f"{agree(m['proteins_tested'], 'protein')} tested; "
                            f"{m['proteins_with_potency']} with a potency value; "
                            f"{m['proteins_at_1uM_or_better']} at 1 uM or better")
        # The counts stay available as data beside the sentence, so that neither
        # reader has to parse prose back into numbers.
        a["excluded_target_types"] = dict(m.get("excluded_target_types") or {})
        a["excluded_line"] = (f"excluded from all counts: "
                              f"{counts_prose(a['excluded_target_types'])}")
    # Last, because it counts the records this view ended up holding and the
    # counts it was given, which is exactly what a reader is being shown against
    # what exists.
    a["records_shown_line"] = records_shown_line(a)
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


def value_text(value) -> str:
    """One computed number as a reader sees it. Never str(None)."""
    return MISSING if value is None else f"{value}"


def qed_text(value) -> str:
    """QED, always to two decimals.

    The terminal printed "QED 0.70" and the page "QED 0.7" for the same
    compound, because row() formatted its own: two renderings of one number,
    each independently composed, which is the drift this module exists to make
    impossible. Two decimals is the more informative of the two, so it is the
    one both readers get.
    """
    return MISSING if value is None else f"{value:.2f}"


# The structure column as cells: which RDKit numbers it shows, in which order,
# under which heading. One definition, so a table's headings and its rows cannot
# drift apart, and so that a page gets labelled strings rather than raw floats to
# format itself. `cells` is the narrow set the side-by-side table shows -- the
# same five the terminal's row() prints -- and `all_cells` is every number RDKit
# computed, for a reader who opens the evidence.
#
# Every heading names a property of the structure. None of them is a grade, a
# band or a score, because combining them into one would be the invented
# classification this column exists without.
#
# The third item is how the value is written. It is here and not at the two
# places that print it: the terminal used to show "QED 0.70  ...  PAINS no"
# while the page showed "0.7 ... none" for the same compound -- both true, both
# composed separately, which is the drift a single layer exists to prevent. The
# PAINS cell names the substructure that matched, because naming what was found
# is what this tool does everywhere else; "YES" was the terminal's own word for
# it and said less.
DRUG_LIKENESS_COLUMNS = (("qed", "QED", qed_text), ("mw", "MW", value_text),
                         ("logp", "logP", value_text),
                         ("lipinski_violations", "Ro5 violations", value_text),
                         ("pains_text", "PAINS", value_text))
DRUG_LIKENESS_ALL = DRUG_LIKENESS_COLUMNS + (
    ("hbd", "HBD", value_text), ("hba", "HBA", value_text), ("tpsa", "TPSA", value_text),
    ("rot_bonds", "rotatable bonds", value_text))


def drug_likeness_cells(d: dict, fields=DRUG_LIKENESS_COLUMNS) -> list[dict]:
    """`fields` as (key, heading, text) cells, each text already a string."""
    return [{"key": k, "heading": h, "text": write(d.get(k))} for k, h, write in fields]


def drug_likeness_columns(fields=DRUG_LIKENESS_COLUMNS) -> list[dict]:
    """The headings alone, for a table that writes its header row once."""
    return [{"key": k, "heading": h} for k, h, _write in fields]


def drug_likeness_view(d: dict) -> dict:
    """The structure column. Computed locally from the structure, and a separate
    claim from anything measured -- the two are never combined into one number,
    which is why there is no band or grade here."""
    out = {k: d[k] for k in ("mw", "logp", "hbd", "hba", "tpsa", "rot_bonds", "qed",
                             "lipinski_violations") if k in d}
    out["pains"] = list(d.get("pains") or [])
    out["pains_text"] = ", ".join(out["pains"]) or "none"
    out["caveat"] = "computed from structure, RDKit; says nothing about activity"
    out["cells"] = drug_likeness_cells(out)
    out["all_cells"] = drug_likeness_cells(out, DRUG_LIKENESS_ALL)
    return out


IDENTITY_FIELDS = (("iupac_name", "IUPAC name"), ("inchi_key", "InChIKey"),
                   ("smiles", "SMILES"))


def compound_view(c: dict, proteins: dict[str, dict], plant: str | None = None) -> dict:
    """Everything either reader shows about one compound, as semantic strings.

    Unpadded and never truncated. The terminal clips the name to its 24-character
    column when it prints; a name clipped here would be data loss, and the page
    would show the clipped string -- one real name in this data is 357
    characters.

    `plant` is the slug of the page this compound is being shown on, where there
    is one: given it, the view carries `page_url`, the address of this compound's
    own page. The terminal passes nothing and gets no link, which is why the key
    is absent rather than empty -- a link to nowhere is worse than no link.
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
            "qed": qed_text(d.get("qed")),
            # The marker travels with the number, here too: a data attribute that
            # dropped the star would let a page say "phase 4" about a compound
            # whose connectivity class, not itself, holds the approved form.
            "phase": phase_text(m),
            # "yes" means ChEMBL holds records against single proteins: tested.
            # Not active, and not necessarily carrying a potency value.
            "measured": "yes" if m["state"] == "measured" else "no",
        },
    }
    if plant:
        out["page_url"] = compound_url(plant, c["identifier"])
    for key in ("name", "iupac_name", "inchi_key", "smiles"):
        if c.get(key):
            out[key] = c[key]
    # The identifiers as labelled rows, so a reader of the page gets the ones
    # that exist and nothing standing in for the ones that do not: 26 of poppy's
    # compounds have no `name` at all. A template cannot ask whether a key is
    # there without deciding something, so the decision is made here.
    out["identity"] = [{"key": k, "heading": h, "text": out[k]}
                       for k, h in IDENTITY_FIELDS if k in out]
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
    return f"VERDICTS  top {agree(top, 'row')}"


def lookup_lines(hits: int, exact: int) -> list[str]:
    """What COCONUT holds for a name a reader asked about.

    The warning is not decoration: with no exact stereochemistry match, every
    number underneath belongs to the skeleton and to no single isomer.
    """
    lines = [f"COCONUT lists {agree(hits, 'record')} with this skeleton for the plant; "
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
            f"{agree(s2['distinct'], 'distinct molecule')}; COCONUT reports "
            f"{agree(s2['total'], 'row')}"
            f"{'' if s2['ok'] else '   INCOMPLETE'}",
            f"{agree(s2['rows_fetched'], 'row')} fetched over {agree(s2['passes'], 'pass')} at "
            f"page sizes {number_list(s2['page_sizes'])}; "
            f"{agree(s2['repeated_rows'], 'repeat')} of a molecule already returned",
            f"{s2['note']}",
            f"= {agree(s2['skeletons'], 'skeleton')} once stereo variants of one structure are "
            f"counted together",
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
        # `columns` and `spans` for the same reason as the side-by-side table's
        # (review I7a): the survivors row's cell spans every column after the
        # count, and the template may neither decide how many that is nor name
        # the headings in an order of its own.
        "columns": [PAGE[k] for k in DROPPED_COLUMNS],
        "spans": dropped_spans(),
        "survivors": {"n": f["survivors"],
                      "text": "SURVIVE and go on to drug-likeness and ChEMBL"},
        "buckets_line": ("organism-count distribution of all fetched: "
                         + "  ".join(f"{k}: {v}"
                                     for k, v in f["organism_count_buckets"].items())),
        "ubiquitous_threshold": f.get("ubiquitous_threshold"),
    }
    rdkit = {
        "key": "rdkit",
        "title": f"RDKIT   drug-likeness computed for {agree(f['survivors'], 'survivor')} "
                 f"(local, no calls)",
        "lines": [],
    }
    chembl = {
        "key": "chembl",
        "title": "STEP 3  ChEMBL   what has each survivor been tested against?",
        "lines": [
            f"match to ChEMBL: {counts_prose(s3['match'])}",
            f"{agree(s3['forms'], 'ChEMBL form')} in all; a connectivity class keeps every "
            f"form, so no isomer is guessed",
            # "; ", because two of the four states hold a comma: this line is the
            # tally of the exact partition NO_DATA_SENTENCES is built on, and a
            # reader has to be able to see where one state ends and the next
            # begins.
            f"activity state:  {counts_prose(s3['activity_state'], separator='; ')}",
            # A target batch ChEMBL did not answer for is absent from the tally
            # above, so a count that looked complete would be wrong. Said only
            # when it happened; absent from a file written before it was kept.
            f"distinct targets seen: {s3['targets_seen']}, by type: "
            f"{counts_prose(s3['targets_by_type'])}"
            + (f"; {s3['targets_unanswered']} target ids NOT ANSWERED by ChEMBL "
               f"(an outage, not targets that do not exist)"
               if s3.get("targets_unanswered") else ""),
        ],
    }
    uniprot = {
        "key": "uniprot",
        "title": "STEP 4  UniProt  what are those proteins, exactly?",
        "lines": [
            # Three quantities, not two. An accession UniProt did not answer for
            # is not an obsolete one: the shortfall used to be reported whole as
            # "NOT RESOLVED (obsolete or merged)", which told a reader a protein
            # was dead whenever a batch had failed. An outage and a retired
            # accession are different claims, so they are counted and printed
            # apart. `unanswered` is absent from a file written before it was
            # kept, where the two cannot be separated after the fact.
            f"{agree(s4['asked_about'], 'accession')} on SINGLE PROTEIN targets asked about; "
            f"{s4['returned']} returned"
            + (f"; {s4['unanswered']} NOT ANSWERED by UniProt (an outage, not a dead "
               f"accession)" if s4.get("unanswered") else "")
            + (f"; {s4['asked_about'] - s4['returned'] - (s4.get('unanswered') or 0)} "
               f"NOT RESOLVED (obsolete or merged)"
               if s4["returned"] + (s4.get("unanswered") or 0) < s4["asked_about"] else ""),
            f"reviewed (SwissProt): {s4['reviewed']}; with a function annotation: "
            f"{s4['with_function']}; with Reactome pathways: {s4['with_reactome']}",
            # Which species a measurement came from is evidence about what the
            # number means: 310 human and 45 rat is a different claim from the
            # reverse, which is why the schema counts them apart. It does not
            # belong behind Python syntax -- and the stored tally is the
            # commonest few, so the proteins it leaves out are counted and
            # disclosed rather than left to look like nothing.
            f"organisms the proteins come from: {counts_prose(s4['organisms'])}"
            + (f", and {agree(_organism_remainder(s4), 'more protein')} from organisms not "
               f"listed (the {agree(len(s4['organisms']), 'commonest', 'are', plural='commonest')}"
               f" shown)"
               if _organism_remainder(s4) else ""),
            "(human and non-human targets are counted separately nowhere yet -- a rat PDE10A "
            "measurement is not a human result)",
        ],
    }
    blocks = [gbif, coconut, filtered, rdkit, chembl, uniprot]
    # Only the filter block has rows, and the page asks every block whether it
    # has any. An absent key would be a page deciding what a block is; an empty
    # list is this function saying so.
    for block in blocks:
        block.setdefault("dropped", [])
    return blocks, filtered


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


# What `retrieved` is, said in the words a reader gets.
#
# Review I6. Both surfaces read "databases answered on {retrieved}", and
# `retrieved` is `time.strftime` at BUILD time (chain.build_result). Every
# response goes through .cache/, so a cache-only rebuild stamps today's date
# over answers given days earlier: poppy's 934 cache entries are all dated
# 2026-12-05 and every regeneration since has been cache-only with the network
# blocked. The page stated a date the databases did not answer on, on every
# page, and the error grew with each rebuild.
#
# Task 12 ruled this Minor on the strength of `calls[].live` 12 -> 0 being
# literally true of a cache-only rebuild. It is -- and it is a different field.
# This one was not examined, and it is the one a reader sees. Naming a date
# nothing answered on is the same class of false provenance claim as naming a
# service that worked, which progress.md:1764 ruled unacceptable.
#
# So the sentence says what the date is. The call ledger beside it is what says
# whether anything was fetched.
BUILT_ON = "result built on"
BUILT_ON_NOTE = "that is when this file was written, not when each database answered"


def _header(result: dict, live: bool) -> dict:
    """What was asked, and where the answers came from.

    One definition for both pages: the compound page is as capable of implying a
    live call that did not happen as the plant page is, and two copies of this
    sentence would be two chances for one of them to stop being true.
    """
    source = LIVE_SOURCE if live else FILE_SOURCE
    return {
        "query": result["query"],
        "retrieved": result["retrieved"],
        "source": source,
        "provenance": f"{source}   ({BUILT_ON} {result['retrieved']}; {BUILT_ON_NOTE})",
    }


def plant_view(result: dict, live: bool = False, plant: str | None = None) -> dict:
    """Everything either reader shows about one plant's result.

    `rows` holds one `compound_view` per survivor, in the terminal's own order
    (see `sort_key`). `live` only changes what the view says about provenance:
    where the answers came from is part of the result, so neither reader may
    imply a live call that did not happen. `plant` is the slug the page is served
    at, which is what gives each row a link to its own page; the terminal passes
    none and gets none.
    """
    steps, filtered = _steps(result)
    survivors = [c for c in result["compounds"] if "dropped" not in c]
    proteins = result.get("proteins") or {}
    rows = [compound_view(c, proteins, plant) for c in sorted(survivors, key=sort_key)]
    return {
        "header": _header(result, live),
        "steps": steps,
        "filtered": filtered,
        "table": {"title": TABLE_TITLE, "columns": COLUMNS, "spans": column_spans()},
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
            "tally_line": (f"across all {agree(len(survivors), 'survivor')}: "
                           f"{counts_prose(result['verdict_tally'], separator='; ')}"),
        },
        "ledger": _ledger(result, live),
    }


def compound_page_view(result: dict, c: dict, plant: str, live: bool = False) -> dict:
    """Everything the page for ONE compound shows.

    The same `compound_view` the table row is built from, so the two cannot
    disagree about the compound they are both about, with the furniture a page
    showing a verdict on its own needs around it: where the answers came from,
    what a verdict does and does not say, what a starred phase means, and the way
    back to the plant whose result this is. None of it is new copy -- every
    string here is the one the plant page already shows.

    `verdicts` carries the preamble alone and no tally: a tally across 259
    survivors is a fact about the plant, and on a page about one compound it
    would read as a fact about this one.
    """
    compound = compound_view(c, result.get("proteins") or {}, plant)
    return {
        "header": _header(result, live),
        "plant": {
            "query": result["query"],
            "url": plant_url(plant),
            "note": one_of_plant(result["query"]),
        },
        "compound": compound,
        # Lifted out of the compound view because it is there only for a compound
        # the local filter dropped, and a template may not ask whether a key
        # exists: absent, and this page would render nothing where the one fact
        # about such a compound belongs.
        "dropped": compound.get("dropped"),
        "phase_note": PHASE_NOTE,
        "verdicts": {"preamble": list(VERDICT_PREAMBLE_LINES), "paragraph": VERDICT_PREAMBLE},
    }


# ------------------------------------------------------------------- the page
# The page's own copy: the labels, headings and notes that only a browser shows.
#
# They live here for the same reason every other string does. A template that
# wrote its own prose would be a second place a claim could be made, and the two
# readers would be free to disagree -- so the templates hold markup and these
# names, and nothing a reader can read is written in them. tests/test_app.py
# enforces that by stripping the tags and the placeholders out of every template
# and asserting that what is left is whitespace.
#
# Nothing here grades, ranks or combines anything. "filter_note" and "no_match"
# exist because hiding rows is the one thing the page can do that the terminal
# cannot, and a hidden row must not read as an absent compound.

# What the search box reaches, in three claims, because leaving any one of them
# out makes this build look like it knows more than it does.
#
# A box that takes a plant name reads as a box that can answer about plants. This
# one resolves against the result files committed to this checkout and nothing
# else: the curated alias table and the GBIF tiers that would answer a common
# name or an ambiguous one are not built, and they need the network, which no
# request here touches. So the first claim bounds the reach, and the third names
# what is missing rather than letting the box imply it is there.
#
# The second is the one this whole tool exists for. "no committed result file"
# and "nothing is known about this plant" are different claims, exactly as "no
# data" and "no activity" are, and a search that answered the first in words
# that read like the second would be the same failure in the front door that the
# verdict rules refuse in the results. It is not a hedge: it is the fact.
SEARCH_ONLY_COMMITTED = ("This build searches only the plants that already have a committed "
                         "result file in this checkout.")
SEARCH_NOT_EVIDENCE = ("A name that matches none of them says what this checkout holds and is "
                       "not evidence about the plant: this build has not run it.")
SEARCH_NEEDS_THE_TIERS = ("Common names and ambiguous names need the curated alias table and "
                          "the GBIF tiers, which are not built yet.")

PAGE = {
    "title": "Pharmakon",
    "tagline": "which of a plant's compounds look like drug candidates, which are already "
               "drugs, and what each verdict rests on",
    "footer": "public data: GBIF, COCONUT, ChEMBL, UniProt, PubChem. Nothing on this page was "
              "computed in the browser.",
    "all_plants": "all plants",

    "index_title": "PLANTS THAT SHIP WITH A COMMITTED RESULT",
    "index_note": "each of these renders from a result file committed to this repository; "
                  "opening one makes no API calls",
    "index_empty": "no committed result file was found, so there is nothing to show yet -- "
                   "which is a fact about this checkout, not about any plant",

    # The box itself, and the two of its three claims that are true before
    # anybody types anything. They render beside it and not behind a click,
    # because what a reader needs is to know the reach of the box before
    # trusting its answer, not after. The third claim is about a name that
    # matched nothing, so it belongs in `no_search_match`, which is the only
    # place it is true.
    "search_label": "plant name, or the slug of a committed result",
    "search_button": "search",
    "search_scope": f"{SEARCH_ONLY_COMMITTED} {SEARCH_NEEDS_THE_TIERS}",

    "steps_title": "HOW THE ANSWER WAS ASSEMBLED",
    "dropped_n": "how many",
    "dropped_reason": "reason",
    "dropped_examples": "examples",

    "drug_likeness_heading": DRUG_LIKENESS_HEADING,
    "activity_heading": ACTIVITY_HEADING,
    "verdict_rules": "WHAT A VERDICT DOES AND DOES NOT SAY",
    "caveat": "caveat",
    "because": "because",
    "no_verdict": "no verdict is recorded for this compound: a gap in this result, and not a "
                  "finding about the compound",
    "evidence_toggle": "the evidence underneath",

    "filters": "show only",
    "filter_note": "a filter hides rows and nothing else: it changes no verdict, and it does "
                   "not rank anything",
    "any": "any",
    "name_filter": "name contains",
    # The one filter that reads a number rather than matching a string, so it is
    # the one that has to say what it does with a compound that has no number:
    # hiding a row is not a judgment about it, and a reader has to be told which
    # of the two is happening.
    "qed_filter": "QED at least (a compound with no QED computed is hidden by this filter, "
                  "not judged by it)",
    "no_match": "no row matches this filter. That is a fact about the filter, not about the "
                "compounds -- clear it to see them again.",

    # The identifiers' own headings are IDENTITY_FIELDS', and a ChEMBL form's
    # are FORM_FIELDS': they are built into the view beside the values they
    # label, so that a label and the value under it cannot come apart.
    "coconut": "COCONUT record",

    # The compound page's own labels. Its two column headings, its verdict
    # section and every sentence about the compound are the plant page's own,
    # reused rather than reworded: a compound read on its own page and the same
    # compound read in the table are one claim, and two wordings would be two.
    # These three are what only that page needs -- the way back, the label on a
    # value the table shows in a column of its own, and what is under the toggle
    # there, which is the records and the proteins and not the whole evidence.
    "this_plant": "every compound for this plant",
    "phase": "ChEMBL development phase",
    "compound_evidence": "the records and the proteins behind them",

    "records_title": "cited potency records",
    "record_pchembl": "pChEMBL",
    "record_type": "assay type",
    "record_target": "target",
    "record_organism": "organism",
    "record_target_id": "ChEMBL target",
    "record_form": "via ChEMBL form",
    "record_proteins": "the proteins behind this record",

    "forms_title": "ChEMBL forms matched",
    "form_id": "ChEMBL id",
    "form_no_counts": "ChEMBL did not answer for this form, so it carries no counts",

    "ledger_step": "step",
    "ledger_database": "database",
    "ledger_calls": "calls",
}

# What a committed result file is called when it cannot be rendered. Listed, not
# hidden: a file silently missing from the list would be the quiet failure the
# schema guard exists to prevent.
UNREADABLE_RESULT = "not listed as a plant, because this build cannot render it:"
NO_SUCH_PLANT = "No committed result for"
PLANTS_THAT_DO = "The plants that do ship with one:"
NO_SUCH_COMPOUND = "No compound with the identifier"
# Not "every compound is linked": the plant page lists the survivors, and the
# ones the local filter dropped are named there without being linked. A refusal
# that overstated where to look would be the same defect as a page that did.
COMPOUNDS_THAT_DO = ("The compounds that survive the filter are each linked from the plant's "
                     "own page.")
# The same fact in the one-word form a column needs, for `--list`. The word was
# chain.main()'s own until the terminal and the page were made to agree.
UNREADABLE_LABEL = "(unreadable)"


def page_title(name: str | None = None) -> str:
    """The browser tab's title. Built here so no template joins two strings."""
    return PAGE["title"] if not name else f"{PAGE['title']} {DASH} {name}"


def unknown_plant(wanted: str, available: list[str]) -> str:
    """A slug with no committed result, and what does exist.

    Never a dead end: the names that work are in the same sentence as the one
    that did not, so a reader is never left guessing what to type.
    """
    have = ", ".join(available) or "none"
    return f"{NO_SUCH_PLANT} {wanted!r}. {PLANTS_THAT_DO} {have}"


def unreadable_result(message: str) -> str:
    return f"{UNREADABLE_RESULT} {message}"


# What a search says when it did not land on one plant. The opening of each is a
# constant so that the suite can empty it and watch an assertion fail; the three
# claims above are the body, composed here rather than reworded, so the box and
# its answer cannot come to say different things about the same reach.
NO_SEARCH_MATCH = "No committed result matches"
NOTHING_TYPED = "No plant name was typed, so nothing was searched for."
# The third state, and the reason it is not the second. Something arrived and
# this build could not read it, which is a fact about the submission; saying "no
# plant name was typed" there would be a false statement about the reader, who
# may well have typed one. Review finding 3: the same rule that keeps "no data",
# "no activity" and "an outage" apart, one claim further forward.
UNREADABLE_SUBMISSION = ("This build could not read the submitted form, so no plant name "
                         "reached it. That is a fact about the submission and not about any "
                         "plant: the box posts a form, and this page reads nothing else.")
MATCHED_SEVERAL = ("matches more than one committed plant, so this build offers the choice "
                   "rather than guessing which was meant:")


def no_search_match(typed: str, available: list[str]) -> str:
    """A typed name that reached no committed result, and what did exist.

    Three claims and a list, in one sentence a reader sees without clicking:
    what this build searched, that the miss is about this checkout and not about
    the plant, what is missing that would answer a common name -- and then the
    plants that are here, the way `unknown_plant` names them, so a typo is a
    typo and never a dead end.

    A blank box gets `NOTHING_TYPED` instead of a quoted empty string: a search
    that never ran cannot have found nothing, and "No committed result matches
    ''" would be this build reporting a result for a question nobody asked.
    """
    have = ", ".join(available) or "none"
    opening = f"{NO_SEARCH_MATCH} {typed.strip()!r}." if typed.strip() else NOTHING_TYPED
    return (f"{opening} {SEARCH_ONLY_COMMITTED} {SEARCH_NOT_EVIDENCE} "
            f"{SEARCH_NEEDS_THE_TIERS} {PLANTS_THAT_DO} {have}")


def several_search_matches(typed: str, matched: list[str]) -> str:
    """A typed name that reached more than one committed plant.

    Named, not counted, and not resolved: the spec's seventh goal is that an
    ambiguous name produces a choice and never a guess, and the shortest way to
    break that would be to redirect to the first match.
    """
    return f"{typed.strip()!r} {MATCHED_SEVERAL} {', '.join(matched)}"


def search_view(found: dict, available: list[str]) -> dict:
    """What the index shows about a search that did not resolve to one plant.

    `found` is `names.resolve_committed`'s answer. The route redirects on a
    single exact match and never reaches here with one, so the two sentences this
    chooses between are the two a reader can be shown -- a choice, or a miss that
    says what this checkout holds.
    """
    if found["kind"] == "several":
        note = several_search_matches(found["typed"],
                                      [e.get("query") or e["slug"] for e in found["matches"]])
    else:
        note = no_search_match(found["typed"], available)
    return {"note": note, "matches": found["matches"]}


def one_of_plant(query: str) -> str:
    """What this page is one of. A compound page shows one row's worth of a
    result, and a reader who arrived at it directly has seen neither the plant it
    belongs to nor the fact that nothing was fetched to build it."""
    return f"one compound of the committed result for {query}; opening it makes no API calls"


def unknown_compound(identifier: str, query: str, held: int) -> str:
    """An identifier this result does not hold, and what it does hold.

    The count, not the list: 366 identifiers in a refusal is not an answer to
    anybody. It says how many exist and where they are, so a mistyped id is a
    typo and not a dead end -- the same rule `unknown_plant` keeps.
    """
    return (f"{NO_SUCH_COMPOUND} {identifier!r} in the committed result for {query}, which "
            f"holds {agree(held, 'compound')}. {COMPOUNDS_THAT_DO}")


# What a refused request says, where the web framework's own phrase would be the
# only thing a reader got. "Not Found" is a status line, not copy: nobody here
# wrote it, and it tells a reader nothing about this tool.
REFUSALS = {
    404: "there is nothing at that address",
    405: "that is not something this page does",
}
DEFAULT_REFUSAL = "this request was refused, and the reason was not recorded"


def refusal(status_code: int, detail: str | None = None) -> str:
    """What to tell a reader about a refused request.

    A detail a route raised is copy from this module and is passed through. A
    detail the framework filled in from the status phrase is not copy at all, so
    it is replaced by copy that somebody wrote.
    """
    try:
        phrase = http.HTTPStatus(status_code).phrase
    except ValueError:
        phrase = None
    if detail and detail != phrase:
        return detail
    return REFUSALS.get(status_code, DEFAULT_REFUSAL)


def result_entry(result: dict) -> dict:
    """One committed result as the index lists it: what was asked, how many
    compounds survived the filter, and when the file was built.

    `--list` prints this same sentence. It used to compose its own,
    "{n} survivors   retrieved {date}", which said "1 survivors" for a plant
    with one survivor and was a second wording of a line the page already had.
    """
    survivors = result["filter"]["survivors"]
    return {
        "query": result["query"],
        "retrieved": result["retrieved"],
        "survivors": survivors,
        # "result built on", never "databases answered on": see BUILT_ON.
        "text": f"{agree(survivors, 'compound', 'survive')} the filter; "
                f"{BUILT_ON} {result['retrieved']}",
    }


# Which `attrs` a reader may filter rows by, and what to call each one. The
# headings say what the value means: "measured" is yes where ChEMBL holds records
# against single proteins, which is tested and is not active.
FILTERS = (("verdict", "verdict"),
           ("evidence", "evidence level"),
           ("measured", "tested against single proteins"),
           ("pains", "PAINS substructure"))


def filter_options(rows: list[dict]) -> list[dict]:
    """The filter controls, with the values these rows actually hold.

    Taken from the rows rather than written out, so a control can never offer a
    value no row carries, and the values themselves are `attrs` strings, built
    above. Sorted, because a control's order is not evidence of anything.

    The key is "options" and not "values": Jinja resolves `thing.values` to
    dict.values before it looks for an item of that name, so a view model may
    not hold a key that shadows a dict method.
    """
    return [{"key": key, "heading": heading,
             "options": sorted({r["attrs"][key] for r in rows})}
            for key, heading in FILTERS]
