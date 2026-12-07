"""The README cannot state a number, or a claim about a number, that the committed data contradicts.

A count in the README is a claim about the data. Task 12 regenerated poppy and the
README table kept the old 25 / 20 for a whole task, because nothing tied the two.

Task 13 closed the README's COUNTS and left its CLAIMS, which is what the final
whole-branch review found (C5): the headline finding read "161 of 259 compounds
have never been tested against anything", and 65 of those 161 were tested -- 33
against single proteins with no potency value reported, 32 carrying activity
records this tool does not count. The one claim this project exists to refuse,
made about its own headline finding, guarded by a test that compared seven
integers and read no sentence. The controller's own README-vs-data sweep
over-matched on digits, so by construction it could not see a false sentence.

So this file now guards two things:

  the verdict table         every count, both directions, as before
  every other numeric claim each one derived from the committed files, with the
                            sentence it appears in pinned so a number cannot be
                            moved out from under its predicate

What it cannot guard, and why: the COCONUT paging probe (352 distinct at
limit=100, 288 at limit=25, 326 one-row, 72 repeated calls) is a measurement of
API behaviour at a moment, not a property of the committed result; and the
`a193f6a` outage history (9 of 146 UniChem calls failed, nine NO VERDICT rows)
is a fact about a commit, since no committed row demonstrates the outage path
any more. Both are named here so their absence is deliberate rather than
overlooked.
"""
import re

from conftest import ROOT

README = ROOT / "README.md"
# `| Verdict | Count |` is the one table in the README that states verdict counts, and it
# is about poppy alone. The README states no foxglove verdict counts, so foxglove is
# deliberately not compared here; if a foxglove table is added, parse it too.
HEADER = "| Verdict | Count |"
ROW = re.compile(r"^\|\s*`(?P<verdict>[^`]+)`[^|]*\|\s*\**(?P<count>\d+)\**\s*\|\s*$")


def _readme_counts() -> dict:
    lines = README.read_text("utf-8").splitlines()
    start = lines.index(HEADER)          # ValueError if the table is renamed: loud, not silent
    counts, rows = {}, 0
    for line in lines[start + 2:]:       # skip the header and the |---|---| rule
        if not line.startswith("|"):
            break                        # the table ends at the first non-table line
        rows += 1
        m = ROW.match(line)
        assert m, f"README verdict table row not understood (would be skipped): {line!r}"
        assert m["verdict"] not in counts, f"README lists {m['verdict']!r} twice"
        counts[m["verdict"]] = int(m["count"])
    assert rows == len(counts)
    return counts


def test_readme_verdict_counts_match_the_committed_poppy_data(poppy):
    stated = _readme_counts()
    assert stated, "parsed no counts from the README table: this test would check nothing"
    live = poppy["verdict_tally"]
    wrong = [f"{v}: README says {n}, data says {live.get(v)}"
             for v, n in stated.items() if live.get(v) != n]
    assert not wrong, "README verdict counts the data contradicts:\n  " + "\n  ".join(wrong)
    # Every verdict the data has must be in the README table too, or it is silently unchecked.
    missing = sorted(set(live) - set(stated))
    assert not missing, f"data has verdicts the README table omits: {missing}"
    compared = len(stated)
    assert compared == len(live) >= 1, f"compared {compared} counts, data has {len(live)}"


# ------------------------------- every other number the README says about the data
def _by_name(result: dict, name: str) -> dict:
    """One compound by COCONUT's own `name`. Raises if the data moved under it."""
    found = [c for c in result["compounds"] if (c.get("name") or "").lower() == name]
    assert len(found) == 1, f"{name!r} is not one compound in this result: {len(found)}"
    return found[0]


def _by_id(result: dict, identifier: str) -> dict:
    found = [c for c in result["compounds"] if c["identifier"] == identifier]
    assert len(found) == 1, f"no compound {identifier!r} in this result"
    return found[0]


NO_POTENCY = ("NO POTENCY MEASURED, DRUG-LIKE", "NO POTENCY MEASURED, NOT DRUG-LIKE")


NEVER_LOOKED = ("no ChEMBL record", "in ChEMBL, nothing measured")


def _nothing_measured_states(poppy) -> dict:
    """The four kinds of nothing behind poppy's 161 NO POTENCY MEASURED rows.

    This is C5's whole substance: the verdict string is one word and the states
    under it are four different claims, only two of which mean nobody looked.
    """
    out: dict[str, int] = {}
    for c in poppy["compounds"]:
        v = c.get("verdict")
        if isinstance(v, dict) and v["verdict"] in NO_POTENCY:
            out[c["activity"]["state"]] = out.get(c["activity"]["state"], 0) + 1
    return out


def _claims(poppy, foxglove) -> list[tuple[str, str, tuple]]:
    """(name, pattern, expected) for every numeric claim the README makes.

    The pattern carries the words around the number on purpose. A regex matching
    the digits alone is the sweep that could not see C5: it is the predicate, not
    the digit, that a claim can get wrong.
    """
    s2, s4 = poppy["step2_coconut"], poppy["step4_uniprot"]
    states = _nothing_measured_states(poppy)
    nothing_measured = sum(poppy["verdict_tally"][v] for v in NO_POTENCY)
    survivors = poppy["filter"]["survivors"]
    never_looked = states["no ChEMBL record"] + states["in ChEMBL, nothing measured"]
    drug_like = [c for c in poppy["compounds"] if isinstance(c.get("verdict"), dict)
                 and c["verdict"]["verdict"] == NO_POTENCY[0]]
    morphine, codeine = _by_name(poppy, "morphine"), _by_name(poppy, "codeine")
    papaverine = _by_name(poppy, "papaverine")
    m, c, pv = morphine["activity"], codeine["activity"], papaverine["activity"]
    return [
        ("COCONUT total and survivors",
         r"\*Papaver somniferum\*, (\d+) compounds from COCONUT, (\d+) surviving the\n"
         r"primary-metabolite filter",
         (s2["total"], survivors)),
        ("the headline finding",
         r"### (\d+) of (\d+) compounds have no single-protein potency value",
         (nothing_measured, survivors)),
        ("not in ChEMBL at all",
         r"\| not in ChEMBL at all [^|]*\|\s*(\d+)\s*\|",
         (states["no ChEMBL record"],)),
        ("in ChEMBL, no activity record",
         r"\| in ChEMBL, carrying no activity record [^|]*\|\s*(\d+)\s*\|",
         (states["in ChEMBL, nothing measured"],)),
        ("tested, no potency value",
         r"\| tested against single proteins, and \*\*not one record reports a potency "
         r"value\*\* \|\s*(\d+)\s*\|",
         (states["measured"],)),
        ("records, none on a single protein",
         r"\| ChEMBL holds activity records, none of them against a single protein[^|]*\|"
         r"\s*(\d+)\s*\|",
         (states["records exist, none on a single protein"],)),
        ("the drug-like rows, by whether anything was recorded",
         r"Of the\s+(\d+)\s+drug-like\s+rows,\s+(\d+)\s+have\s+no\s+ChEMBL\s+record\s+or\s+"
         r"activity\s+record\s+of\s+any\s+kind;\s+the\s+other\s+(\d+)\s+were\s+assayed",
         (len(drug_like), sum(1 for c in drug_like if c["activity"]["state"] in NEVER_LOOKED),
          sum(1 for c in drug_like if c["activity"]["state"] not in NEVER_LOOKED))),
        ("the split, stated in prose",
         r'So "never been tested against anything" is true of (\d+) of the (\d+) and false '
         r"of\nthe other (\d+)\.",
         (never_looked, nothing_measured, nothing_measured - never_looked)),
        ("codeine and morphine QED",
         r"\| QED \(shape, RDKit\) \| \*\*(\d\.\d\d)\*\* \| (\d\.\d\d) \|",
         (f"{codeine['drug_likeness']['qed']:.2f}", f"{morphine['drug_likeness']['qed']:.2f}")),
        ("codeine and morphine best potency",
         r"\| Best potency vs mu-opioid receptor \| pChEMBL (\d\.\d\d) \| \*\*pChEMBL "
         r"(\d\.\d\d)\*\* \|",
         (f"{c['best'][0]['pchembl']:.2f}", f"{m['best'][0]['pchembl']:.2f}")),
        ("codeine and morphine proteins at 1 uM",
         r"\| Proteins at . 1 .M \| (\d+) \| (\d+) \|",
         (c["proteins_at_1uM_or_better"], m["proteins_at_1uM_or_better"])),
        ("the morphine connectivity class",
         r"COCONUT holds (five) records for this plant sharing morphine's connectivity "
         r"block\n`(\w+)`",
         ("five", morphine["inchi_key"].split("-")[0])),
        ("morphine's records and single-protein records",
         r"Morphine has ([\d,]+) activity records; only (\d+) are against single proteins",
         (m["records_all"], m["records_single_protein"])),
        ("what morphine's non-protein records are",
         r"rest are (\d+) `ORGANISM`, (\d+) `UNCHECKED`, (\d+) `ADMET`",
         (m["excluded_target_types"]["ORGANISM"],
          m["excluded_target_types"]["UNCHECKED"],
          m["excluded_target_types"]["ADMET"])),
        ("papaverine's records",
         r"Papaverine has\n([\d,]+) records and (\d+) on single proteins",
         (pv["records_all"], pv["records_single_protein"])),
        ("papaverine's proteins and potency values",
         r"(\d+) proteins tested, (\d+) with a potency value",
         (pv["proteins_tested"], pv["proteins_with_potency"])),
        ("papaverine's strongest record",
         r"\(pChEMBL (\d\.\d\d)\) is a `Potency` screening readout",
         (f"{pv['best'][0]['pchembl']:.2f}",)),
        ("the COCONUT sweep that worked",
         r"\*\*(\d+) of (\d+)\*\* . ([\d,]+) rows fetched, ([\d,]+) of them repeats",
         (s2["distinct"], s2["total"], s2["rows_fetched"], s2["repeated_rows"])),
        ("the UniProt step",
         r"the run is (\d+) single-protein UniProt accessions asked about and\n(\d+) returned "
         r". (\d+) reviewed, (\d+) with a function annotation, (\d+) with Reactome\n"
         r"cross-references, (\d+) human and (\d+) rat",
         (s4["asked_about"], s4["returned"], s4["reviewed"], s4["with_function"],
          s4["with_reactome"], s4["organisms"]["Homo sapiens"],
          s4["organisms"]["Rattus norvegicus"])),
        ("the Reactome input already in hand",
         r"the UniProt step already\ncollects (\d+) Reactome cross-references",
         (s4["with_reactome"],)),
        ("the three foxglove rows the outage would have denied",
         r"`(CNP[\d.]+)` and `(CNP[\d.]+)` have (\d+) and (\d+)\npotency values and read "
         r"`PROBABLY AN ASSAY ARTIFACT`, and `(CNP[\d.]+)` reads\n"
         r"`SKELETON HAS MEASURED ACTIVITY`",
         ("CNP0142639.7", "CNP0213332.1",
          _by_id(foxglove, "CNP0142639.7")["activity"]["proteins_with_potency"],
          _by_id(foxglove, "CNP0213332.1")["activity"]["proteins_with_potency"],
          "CNP0150344.0")),
    ]


def _normalise(value) -> str:
    return str(value).replace(",", "")


def test_every_numeric_claim_in_the_readme_matches_the_committed_data(poppy, foxglove):
    """Each claim's sentence found once, and each number in it derived, not typed.

    The two assertions that make this provable rather than decorative: the
    pattern must match EXACTLY ONCE (a renamed heading or a reworded sentence
    fails loudly instead of silently checking nothing), and the count of claims
    compared is asserted, so a claim deleted from the table above cannot pass as
    a claim that holds.
    """
    text = README.read_text("utf-8")
    claims = _claims(poppy, foxglove)
    wrong, unmatched = [], []
    for name, pattern, expected in claims:
        found = re.findall(pattern, text)
        if len(found) != 1:
            unmatched.append(f"{name}: matched {len(found)} times, expected exactly 1")
            continue
        got = found[0] if isinstance(found[0], tuple) else (found[0],)
        assert len(got) == len(expected), (name, got, expected)
        if tuple(_normalise(g) for g in got) != tuple(_normalise(e) for e in expected):
            wrong.append(f"{name}: README says {got}, data says {expected}")
    assert unmatched == [], "README sentences this guard no longer finds:\n  " + "\n  ".join(
        unmatched)
    assert wrong == [], "README claims the data contradicts:\n  " + "\n  ".join(wrong)
    assert len(claims) == 21, f"the claim table holds {len(claims)} claims"


def test_the_readme_does_not_say_the_never_tested_thing_about_all_161(poppy):
    """C5 as its own assertion, because it is the claim and not a count.

    "never been tested against anything" is true of the 96 rows with no ChEMBL
    record and no activity record, and false of the 65 that were tested. The
    README may say it of the 96; it may not say it of the verdict, of the 161, or
    of the plant.

    Two rules, because the sentence is legitimate where it is being DENIED:

      no heading may carry it at all -- the heading is the claim a reader takes
      away, and the heading is where C5 lived;
      anywhere the words appear within sight of the full count, the correction
      has to be in sight too.
    """
    text = README.read_text("utf-8")
    states = _nothing_measured_states(poppy)
    total = sum(poppy["verdict_tally"][v] for v in NO_POTENCY)
    never_looked = states["no ChEMBL record"] + states["in ChEMBL, nothing measured"]
    looked_at = total - never_looked
    assert looked_at > 0, "no row contradicts the claim, so this test checks nothing"
    words = re.compile(r"never (?:been )?tested|nobody has looked|has looked at none")
    headings = [ln for ln in text.split("\n") if ln.startswith("#")]
    assert headings, "parsed no headings: this half of the test would check nothing"
    bad_headings = [ln for ln in headings if words.search(ln)]
    assert bad_headings == [], f"a README heading claims it: {bad_headings}"
    near = 0
    for m in words.finditer(text):
        window = text[max(0, m.start() - 220):m.end() + 220]
        if str(total) not in window:
            continue
        near += 1
        assert str(never_looked) in window or "false of" in window, (
            f"{m.group(0)!r} sits within sight of {total}, which is false for {looked_at} "
            f"of them, and the correction is not in sight:\n{window}")
    assert near >= 1, "the sweep found no occurrence to judge, so it proved nothing"
    # And the gloss the README prints beside the verdict is the one present.py prints,
    # so the two cannot be reworded apart.
    from server import present
    for name in NO_POTENCY:
        assert f"`{name}` — {present.VERDICTS[name]}" in text


# ------------------------------------- the README's claims about the repository
#
# Review I4, which the controller's triage did not list and which is fixed here
# anyway: the README said "There is no server and no deployment target" while
# server/app.py, present.py, templates/, static/ and a 1,463-line test file all
# shipped, and the repository-layout block described server/chain.py as "console
# only" and named none of them. A reader who cloned this branch could not find
# the page. A false sentence about the repository in the file this project treats
# as its primary honesty surface is the same defect class as C5, so it is held
# the same way: against what is on disk, not against prose.
LAYOUT = re.compile(r"^## Repository layout\s*\n+```\n(.*?)\n```", re.MULTILINE | re.DOTALL)
# Each path a reader must be able to find, and why it is load-bearing enough to
# name. Derived from disk below, never from this list alone.
MUST_BE_DOCUMENTED = (
    "server/app.py",        # the server the README used to deny existed
    "server/present.py",    # the single copy layer, the project's whole shape
    "server/templates/",    # where the strings are placed
    "server/static/",       # app.css and app.js, both guarded by the suite
    "tests/",               # 432 tests, unmentioned
)


def test_the_readme_does_not_deny_the_server_it_ships():
    """The sentence itself, and the claim under it: every path named here must
    exist, so this test cannot pass by being out of date in the other direction.
    """
    text = README.read_text("utf-8")
    for path in MUST_BE_DOCUMENTED:
        assert (ROOT / path).exists(), f"{path} does not exist, so this test checks nothing"
    denials = re.compile(r"no server|there is no local server|console only")
    offending = [ln for ln in text.split("\n") if denials.search(ln)]
    assert offending == [], f"the README denies what it ships: {offending}"
    # And it says how to run it, with the module path that actually serves.
    assert "uvicorn server.app:app" in text
    assert "server.app" in text and "present.py" in text


def test_the_repository_layout_block_names_every_shipped_part():
    """The layout block is the one place a reader looks for the shape of the
    repository. It listed `server/chain.py` and omitted the five entries above."""
    text = README.read_text("utf-8")
    block = LAYOUT.search(text)
    assert block is not None, "no repository-layout block: this test would check nothing"
    listed = block.group(1)
    missing = [p for p in MUST_BE_DOCUMENTED if p.rstrip("/") not in listed]
    assert missing == [], f"the layout block omits {missing}"
    # Every path the block DOES name is a path that exists, bar the two it says
    # outright are not committed, and the glob for the per-plant results.
    said = re.findall(r"^(\S+)", listed, flags=re.MULTILINE)
    assert len(said) >= 10
    for path in said:
        if path in ("plantgraph/", ".cache/") or "*" in path:
            continue
        assert (ROOT / path).exists(), f"the layout block names {path}, which is not here"
