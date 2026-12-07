"""Pharmakon chain, first three steps, console only.

    1 GBIF     is this an accepted plant name?            (live, cached)
    2 COCONUT  which compounds are reported in it?        (live, cached; ALL of them)
      filter   drop primary metabolites                   (local rules, every drop explained)
      RDKit    drug-likeness of everything that survives  (local arithmetic)
    3 ChEMBL   what has each survivor been tested on?     (live, cached)

Plain code: one fixed call shape per step, each step feeding the next. No
identifier is constructed here; every one printed was returned by the database
named beside it.

Two things are reported side by side and never combined:
  drug-likeness      computed from the structure. Says the molecule has the
                     right shape. Says nothing about whether it does anything.
  measured activity  ChEMBL records against single proteins. The only column
                     that reports something observed.

Usage:  python server/chain.py "Papaver somniferum" [--show morphine,codeine]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from rdkit import Chem, RDLogger
from rdkit.Chem import QED, Crippen, Descriptors, Lipinski, rdMolDescriptors
from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams

try:  # `python server/chain.py` puts server/ on sys.path, not the repository root
    from server import present
except ImportError:  # ... so the script path reaches it as a plain module
    import present  # type: ignore[no-redef]

RDLogger.DisableLog("rdApp.*")

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / ".cache" / "http"

GBIF_MATCH = "https://api.gbif.org/v1/species/match"
COCONUT_SEARCH = "https://coconut.naturalproducts.net/api/search"
CHEMBL = "https://www.ebi.ac.uk/chembl/api/data"
UNICHEM_CONNECTIVITY = "https://www.ebi.ac.uk/unichem/api/v1/connectivity"
USER_AGENT = "pharmakon/0.1 (research prototype)"

# A compound reported in this many organisms or more cannot explain what one
# plant does. This is a judgment call, printed with every run so it can be
# argued with; the organism-count distribution is printed beside it.
UBIQUITOUS_ORGANISM_COUNT = 100

CALLS: list[dict] = []  # every outbound call, for the ledger printed at the end
# After this many failures in a row a database is treated as down for the rest
# of the run: later calls to it are skipped and recorded, not retried for hours.
BREAKER_LIMIT = 4
_consecutive_failures: Counter = Counter()


def _progress(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def fetch(step: str, database: str, url: str, body: dict | None = None) -> dict | None:
    """GET (or POST json) with an on-disk cache. Returns parsed JSON or None."""
    payload = json.dumps(body, sort_keys=True).encode() if body is not None else None
    key = hashlib.sha256(url.encode() + b"\n" + (payload or b"")).hexdigest()[:24]
    path = CACHE_DIR / f"{key}.json"
    entry = {"step": step, "database": database, "url": url, "body": body}
    CALLS.append(entry)
    if path.exists():
        entry.update(status=200, source="cache", ms=0)
        return json.loads(path.read_text(encoding="utf-8"))

    if _consecutive_failures[database] >= BREAKER_LIMIT:
        entry.update(status=None, source="skipped", ms=0,
                     error=f"skipped: {database} failed {BREAKER_LIMIT} calls in a row")
        return None
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=payload, headers=headers)
    data = None
    for attempt in range(2):  # transient failures only; a 4xx is final
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                raw = response.read()
            entry.update(status=200, source="live", error=None,
                         ms=round((time.monotonic() - started) * 1000))
            data = json.loads(raw)
            break
        except urllib.error.HTTPError as err:
            entry.update(status=err.code, source="live", error=str(err.reason),
                         ms=round((time.monotonic() - started) * 1000))
            if err.code < 500 and err.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            entry.update(status=None, source="live", error=str(err),
                         ms=round((time.monotonic() - started) * 1000))
        time.sleep(2 * (attempt + 1))
    _progress(f"  [{len(CALLS):>4}] step {step:<3} {database:<8} "
              f"{entry.get('status')} {entry.get('ms')} ms" + ("" if data is not None
                                                             else f"  FAILED {entry.get('error')}"))
    if data is None:
        _consecutive_failures[database] += 1
        return None
    _consecutive_failures[database] = 0
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    time.sleep(0.2)  # be polite to the public services
    return data


def answered(data: dict | None, key: str) -> bool:
    """Did this parsed response actually answer, as opposed to parse?

    One helper at every fetch site, because this file has now shipped the same
    defect three times through three different doors: `(data or {})` in step 3b,
    `(data or {})` in step 4 (696c8a4), and then -- found by the final review --
    `data.get("sources") or []` in step 3b again (C4) and `data.get("results",
    [])` in step 4 again (C3). Each time an HTTP 200 whose body does not carry
    the key was read as an affirmative absence: "not in ChEMBL", "obsolete or
    merged". "no data", "no activity" and "an outage" are three distinct claims
    in this tool, and a well-formed answer containing nothing is the third.

    A key PRESENT and empty is an answer and returns True: `sources: []` means
    UniChem looked and found none, which is a finding. Only a missing key is an
    outage. `fetch` already returns None for a refusal, so callers test both --
    the two conditions are different failures and are kept visibly apart.
    """
    return isinstance(data, dict) and key in data


# UniChem's documented not-found answer: HTTP 200 and this exact body, with no
# `sources` key. It says UniChem has no entry for the key, which is the same
# finding as `sources: []`.
UNICHEM_NOT_FOUND = {"response": "Not found"}


def unichem_found_nothing(data: dict | None) -> bool:
    """UniChem's documented not-found body: an answer, not an outage."""
    return data == UNICHEM_NOT_FOUND


# --------------------------------------------------------------------- step 1
def step1_gbif(name: str) -> dict:
    data = fetch("1", "GBIF", f"{GBIF_MATCH}?name={urllib.parse.quote(name)}")
    if data is None or not answered(data, "matchType"):
        # A 200 with no `matchType` used to yield ok=True with every field None,
        # and run_chain's guard tests `== "NONE"`, so the run went on and swept
        # COCONUT for the typed name as though GBIF had accepted it. GBIF's
        # match endpoint always states a matchType; a body without one did not
        # answer, and the run stops rather than inventing a taxon.
        return {"ok": False}
    out = {
        "ok": True,
        "match_type": data.get("matchType"),
        "confidence": data.get("confidence"),
        "matched_name": data.get("scientificName"),
        "canonical_name": data.get("canonicalName"),
        "rank": data.get("rank"),
        "status": data.get("status"),
        "kingdom": data.get("kingdom"),
        "family": data.get("family"),
        "usage_key": data.get("usageKey"),
        # For a synonym GBIF returns the accepted species in `species`.
        "accepted_name": data.get("species") if data.get("status") != "ACCEPTED"
        else data.get("canonicalName"),
    }
    out["record"] = f"https://www.gbif.org/species/{out['usage_key']}" if out["usage_key"] else None
    return out


# --------------------------------------------------------------------- step 2
# COCONUT's paging loses rows. Probed on Papaver somniferum (366 reported):
#   - a full sweep at limit=100 fetches 366 rows but only 352 distinct ones;
#     14 rows repeat a molecule already returned. That is deterministic -- 72
#     repeated calls across all three accepted sorts never moved off 352.
#   - the only accepted `sort` values are `recent` and `relevance`, and page 1
#     holds the same 100 molecules under all three orderings, so sorting cannot
#     partition the query.
#   - smaller pages lose MORE (limit=25 -> 288 distinct): every page boundary is
#     a chance to reshuffle. But different page sizes lose different rows, so
#     their union is larger than any single sweep (-> 360).
# So: don't fight the paging, partition it away. Sweep at several page sizes,
# and if that is still short, fall back to one row per query (limit=1), where
# there is no second page for a row to fall through.
COCONUT_PAGE_SIZES = [100, 99, 90, 80, 75, 60]
COCONUT_ROW_PARTITION_LIMIT = 1200  # don't do the one-row sweep for a huge taxon


def _coconut_page(taxon: str, limit: int, page: int) -> dict | None:
    data = fetch("2", "COCONUT", COCONUT_SEARCH,
                 {"type": "tags", "tagType": "organisms", "query": taxon,
                  "limit": limit, "page": page})
    # A 200 whose body has no `data` block raised KeyError here. It is a page
    # that did not arrive, which is what None already means to the caller: the
    # sweep moves on and `ok` stays False unless the union reaches COCONUT's own
    # total, so a missing page cannot read as a complete sweep.
    return data["data"] if answered(data, "data") else None


def step2_coconut(taxon: str) -> dict:
    """Every compound COCONUT reports for the organism. Never a slice."""
    seen: dict[str, dict] = {}
    total, rows, used = None, 0, []
    for limit in COCONUT_PAGE_SIZES:
        used.append(limit)
        page, last_page = 1, 1
        while page <= last_page:
            block = _coconut_page(taxon, limit, page)
            if block is None:
                break
            total, last_page = block.get("total"), block.get("last_page", 1)
            for r in block.get("data", []):
                rows += 1
                seen.setdefault(r["identifier"], r)
            page += 1
        if total is not None and len(seen) >= total:
            break

    # The note is stored and then printed to a reader, so the page sizes go
    # through present.number_list rather than str(list).
    note = (f"one sweep at {used[0]} returned every row COCONUT reports" if len(used) == 1
            else f"union of sweeps at page sizes {present.number_list(used)}; no single sweep "
                 f"returns all rows")
    if total is not None and len(seen) < total <= COCONUT_ROW_PARTITION_LIMIT:
        # Last resort: one row per query, so no sub-query has a second page for a
        # row to fall through. Probed on Papaver somniferum this returns only 326
        # distinct of 366 on its own -- row N is not stable between requests
        # either -- but it loses DIFFERENT rows, so it still adds to the union.
        used.append(1)
        before = len(seen)
        for page in range(1, total + 1):
            block = _coconut_page(taxon, 1, page)
            if block is None:
                continue
            for r in block.get("data", []):
                rows += 1
                seen.setdefault(r["identifier"], r)
        note = (f"union of sweeps at page sizes {present.number_list(used[:-1])}, then one row "
                f"per query over all {present.agree(total, 'row')}, which added "
                f"{len(seen) - before} more; "
                f"COCONUT's row order is not stable between requests, so no single query shape "
                f"returns everything")

    return {"ok": total is not None and len(seen) >= total, "total": total,
            "passes": len(used), "page_sizes": used, "rows_fetched": rows,
            "repeated_rows": rows - len(seen), "note": note,
            "compounds": list(seen.values())}


def resolve_name(name: str) -> str | None:
    """Compound name -> InChIKey, from PubChem. COCONUT's own names are often
    registry numbers or index names, so a typed name cannot be matched on them."""
    data = fetch("0", "PubChem", "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/"
                 f"{urllib.parse.quote(name)}/property/InChIKey/JSON")
    try:
        return data["PropertyTable"]["Properties"][0]["InChIKey"]  # type: ignore[index]
    except (TypeError, KeyError, IndexError):
        return None


# ------------------------------------------------- primary-metabolite filter
_AMINO_ACID = Chem.MolFromSmarts("[NX3,NX4+;!$(N-C=O)][CX4][CX3](=O)[OX2H1,OX1-]")
_N_GLYCOSIDE = Chem.MolFromSmarts("[#7;R][CX4;R]1[OX2;R][CX4;R][CX4;R][CX4;R]1")
_PHOSPHATE = Chem.MolFromSmarts("P(=O)(O)(O)")


def primary_metabolite_reason(mol: Chem.Mol, organism_count: int | None) -> str | None:
    """Why this compound is set aside as a primary metabolite, or None.

    Structural classes first (they hold wherever the compound is found), then
    the organism count. Each rule is deliberately crude and named in the output.
    """
    atoms = Counter(a.GetSymbol() for a in mol.GetAtoms())
    carbons, oxygens = atoms.get("C", 0), atoms.get("O", 0)
    only_cho = set(atoms) <= {"C", "O"}
    heavy = mol.GetNumHeavyAtoms()
    rings = mol.GetRingInfo().NumRings()
    aromatic = any(a.GetIsAromatic() for a in mol.GetAtoms())

    if heavy <= 4 or carbons == 0:
        return "class: trivial small molecule or inorganic"
    if mol.HasSubstructMatch(_AMINO_ACID) and heavy <= 16:
        return "class: simple alpha-amino acid"
    if mol.HasSubstructMatch(_N_GLYCOSIDE) or mol.HasSubstructMatch(_PHOSPHATE):
        return "class: nucleoside, nucleotide or sugar phosphate"
    if only_cho and not aromatic and oxygens / carbons >= 0.8:
        return "class: sugar, polyol or small organic acid"
    if only_cho and rings == 0 and carbons >= 8 and oxygens <= 4:
        return "class: aliphatic lipid (fatty acid, fatty alcohol, alkane)"
    if organism_count is not None and organism_count >= UBIQUITOUS_ORGANISM_COUNT:
        return f"ubiquitous: reported in {present.agree(organism_count, 'organism')}"
    return None


# -------------------------------------------------------------- drug-likeness
_PAINS = FilterCatalog(FilterCatalogParams(FilterCatalogParams.FilterCatalogs.PAINS))


def drug_likeness(mol: Chem.Mol) -> dict:
    mw, logp = Descriptors.MolWt(mol), Crippen.MolLogP(mol)
    hbd, hba = Lipinski.NumHDonors(mol), Lipinski.NumHAcceptors(mol)
    return {
        "mw": round(mw, 1),
        "logp": round(logp, 2),
        "hbd": hbd,
        "hba": hba,
        "tpsa": round(rdMolDescriptors.CalcTPSA(mol), 1),
        "rot_bonds": rdMolDescriptors.CalcNumRotatableBonds(mol),
        "qed": round(QED.qed(mol), 2),
        "lipinski_violations": sum([mw > 500, logp > 5, hbd > 5, hba > 10]),
        "pains": sorted({e.GetDescription() for e in _PAINS.GetMatches(mol)}),
    }


# --------------------------------------------------------------------- step 3
ACTIVITY_FIELDS = ("target_chembl_id,standard_type,standard_relation,standard_value,"
                   "standard_units,pchembl_value,assay_chembl_id,assay_type,document_chembl_id")
TARGET_FIELDS = "target_chembl_id,target_type,pref_name,organism,target_components"

# A compound with potency at or below 1 uM against this many single proteins is
# flagged as implausibly broad rather than reported as unusually promising.
PROMISCUOUS_PROTEINS = 20
POTENT = 6.0  # pChEMBL 6 == 1 uM

# A "Potency" readout comes from a screening campaign, not from an assay built
# for one target. It is evidence of a different, weaker kind, so it is counted
# and reported separately everywhere and never averaged in with the rest.
# Defined in present.py, because the same literal is also the word printed beside
# a record, and one definition cannot drift from itself. The dependency only runs
# this way: present.py imports nothing back, so `python server/chain.py` still
# reaches it with only server/ on sys.path.
SCREENING_TYPE = present.SCREENING_TYPE
# The three species whose counts a reader needs in order to judge whether the
# evidence transfers to a human. Everything else, and an unrecorded organism,
# is "other" -- a bucket, not a judgement about the species in it.
SPECIES_BUCKETS = {"Homo sapiens": "human", "Rattus norvegicus": "rat",
                   "Mus musculus": "mouse"}
SPECIES_KEYS = ("human", "rat", "mouse", "other")
# A record whose standard_type ChEMBL left unset is NOT rounded up into
# "quantified": an undeclared readout is not a developed concentration-response
# assay. It gets its own bucket rather than being dropped, so that the three
# buckets still sum to records_single_protein and no record goes unreported.
ASSAY_TYPE_KEYS = ("quantified", "screening", "undeclared")


def step3_molecules(compounds: list[dict]) -> None:
    """Attach c['chembl'] with every ChEMBL form the structure can be tied to.

    An exact InChIKey match ties the evidence to this compound. Where COCONUT's
    key is not in ChEMBL, UniChem's connectivity search returns every ChEMBL
    entry sharing the connectivity block -- all of them are kept, because the
    source's stereochemistry is not trustworthy enough to pick one. Evidence
    from such a class can only be read at skeleton level.

    `failed` maps a key to the database that refused to answer for it, because
    two different services are asked here and an outage has to name the one that
    actually failed. Foxglove's nine UniChem 500s were all reported as "ChEMBL
    did not answer" while ChEMBL answered every call it was given.
    """
    by_key: dict[str, list[dict]] = defaultdict(list)
    for c in compounds:
        by_key[c["standard_inchi_key"]].append(c)
    keys = list(by_key)
    found: dict[str, dict] = {}
    failed: dict[str, str] = {}
    for i in range(0, len(keys), 20):
        batch = keys[i:i + 20]
        data = fetch("3a", "ChEMBL", f"{CHEMBL}/molecule.json?limit=100"
                     f"&molecule_structures__standard_inchi_key__in={','.join(batch)}")
        if data is None or not answered(data, "molecules"):
            failed.update(dict.fromkeys(batch, "ChEMBL"))
            continue
        for mol in data["molecules"]:
            found[mol["molecule_structures"]["standard_inchi_key"]] = mol

    # Fallback for keys with no exact match: UniChem's connectivity search,
    # which ignores stereochemistry and says so. (ChEMBL's own prefix search on
    # InChIKey is an unindexed scan that takes minutes per call.)
    loose: dict[str, list[str]] = {}
    for key in keys:
        if key in found or key in failed:
            continue
        data = fetch("3b", "UniChem", UNICHEM_CONNECTIVITY,
                     {"type": "inchikey", "compound": key, "searchComponents": False})
        if unichem_found_nothing(data):
            # UniChem answered: it has no entry for this key. Same finding as
            # `sources: []`, so the key contributes no forms and ends at
            # "not in ChEMBL". C4 below was right that an unrecognisable body is
            # an outage and wrong to sweep this one documented answer in with it;
            # every OTHER body lacking `sources` still takes the outage path.
            loose[key] = []
            continue
        if data is None or not answered(data, "sources"):
            # Review C4. `data is None` was handled; a 200 whose body does not
            # contain the key was not, and it collapsed two different claims --
            # "UniChem says no ChEMBL entry shares this connectivity block"
            # (legitimately `sources: []`) and "UniChem returned a body that
            # says nothing". The second fell through the `else` below to
            # {"match": "not in ChEMBL"}, which measured_activity treats as an
            # ANSWER and gives _zero_aggregates -- violating that function's own
            # invariant ("aggregates present if and only if ChEMBL answered")
            # and publishing an absence from ChEMBL on the strength of nothing.
            # `sources: []` and `sources: null` keep their current meaning.
            failed[key] = "UniChem"
            continue
        loose[key] = sorted({s["compoundId"] for s in data["sources"] or []
                             if s.get("shortName") == "chembl"})
    wanted = sorted({cid for ids in loose.values() for cid in ids})  # every form, not the first
    by_id: dict[str, dict] = {}
    # Ids this call could not answer for. `(data or {})` used to swallow the
    # failure: the forms simply did not arrive, and a class whose members ChEMBL
    # never described read as a class with fewer members, or as no match at all.
    # That is an outage wearing absence's clothes, which is the one thing this
    # file may not do, so the ids are recorded and their keys reported as an
    # outage below.
    unanswered_ids: set[str] = set()
    for i in range(0, len(wanted), 40):
        batch_ids = wanted[i:i + 40]
        data = fetch("3b", "ChEMBL", f"{CHEMBL}/molecule.json?limit=100"
                     f"&molecule_chembl_id__in={','.join(batch_ids)}")
        if data is None or not answered(data, "molecules"):
            unanswered_ids.update(batch_ids)
            continue
        for mol in data["molecules"]:
            by_id[mol["molecule_chembl_id"]] = mol

    def lookup_failed(database: str) -> dict:
        return {"match": "lookup failed", "evidence_level": None, "forms": [],
                "database": database}

    for key, group in by_key.items():
        if key in found:
            rec = {"match": "exact", "evidence_level": "compound",
                   "forms": [{"molecule": found[key]}]}
        elif key in failed:
            rec = lookup_failed(failed[key])
        elif any(cid in unanswered_ids for cid in loose.get(key) or ()):
            # UniChem named the class; ChEMBL did not answer for part of it, so
            # the range across the class is unknown rather than narrower.
            rec = lookup_failed("ChEMBL")
        elif loose.get(key):
            forms = [{"molecule": by_id[cid]} for cid in loose[key] if cid in by_id]
            rec = ({"match": "connectivity class", "evidence_level": "skeleton",
                    "forms": forms, "forms_in_chembl": len(loose[key])}
                   if forms else lookup_failed("ChEMBL"))
        else:
            rec = {"match": "not in ChEMBL", "evidence_level": None, "forms": []}
        for c in group:
            c["chembl"] = json.loads(json.dumps(rec))  # independent copy per compound


def step3_activities(compounds: list[dict]) -> None:
    """Attach every activity record of every form (paged, never truncated)."""
    done: dict[str, dict] = {}
    for c in compounds:
        for form in c["chembl"]["forms"]:
            mid = form["molecule"]["molecule_chembl_id"]
            if mid not in done:
                acts, offset, total, ok = [], 0, None, True
                while total is None or offset < total:
                    data = fetch("3c", "ChEMBL",
                                 f"{CHEMBL}/activity.json?limit=1000&offset={offset}"
                                 f"&molecule_chembl_id={mid}&only={ACTIVITY_FIELDS}")
                    if data is None or not (answered(data, "activities")
                                            and answered(data, "page_meta")):
                        # A page without either key is a page that did not
                        # arrive. `ok` False makes the form unanswered, which
                        # _form_stats turns into an outage for the whole
                        # compound -- never a shorter list of activities read as
                        # the complete one.
                        ok = False
                        break
                    total = data["page_meta"]["total_count"]
                    acts.extend(data["activities"])
                    offset += 1000
                done[mid] = {"activities": acts, "activity_total": total, "complete": ok}
            form.update(done[mid])


def step3_targets(compounds: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """Look up the type of every target seen, so non-proteins can be excluded.

    Returns the targets, and the ids of every batch that did not answer, so a
    half-failed run can be told from a good one."""
    ids = sorted({a["target_chembl_id"] for c in compounds
                  for form in c["chembl"]["forms"] for a in form.get("activities", [])
                  if a.get("target_chembl_id")})
    targets: dict[str, dict] = {}
    unanswered: list[str] = []
    for i in range(0, len(ids), 40):
        batch = ids[i:i + 40]
        data = fetch("3d", "ChEMBL", f"{CHEMBL}/target.json?limit=100"
                     f"&target_chembl_id__in={','.join(batch)}&only={TARGET_FIELDS}")
        if data is None or not answered(data, "targets"):
            # A batch that did not answer leaves its target ids out of `targets`,
            # and _form_stats then marks every form referencing one unanswered,
            # which becomes NO VERDICT for that compound. That is the protection;
            # what it does not cover is step4_uniprot asking about fewer
            # accessions. The ids are returned and counted in the result file
            # (step3_chembl.targets_unanswered), and present.py discloses the
            # count on the page's step 3 line (review I2: recorded and disclosed).
            unanswered.extend(batch)
            continue
        for t in data["targets"]:
            targets[t["target_chembl_id"]] = t
    return targets, unanswered


def _zero_aggregates() -> dict:
    """The aggregates of a real answer that contains nothing.

    INVARIANT, which Task 7 may rely on: "aggregates" is present if and only if
    ChEMBL answered. "no ChEMBL record" is an answer -- it says this structure is
    not in ChEMBL -- so it carries these zeros, and `state` is what tells a
    reader that nothing was there to count. The two DID NOT ANSWER paths
    carry no "aggregates" key at all, because zeros there would assert we know
    something we do not. A fresh dict each call: never share a mutable default.
    """
    return {"single_protein_targets": 0, "with_pchembl": 0, "at_1uM_or_better": 0,
            "best_quantified": None, "best_screening_pchembl": None,
            "species": dict.fromkeys(SPECIES_KEYS, 0),
            "assay_types": dict.fromkeys(ASSAY_TYPE_KEYS, 0),
            "class_contains_approved_drug": False}


def _citation(pchembl: float, standard_type: str | None, target: dict,
              activity: dict) -> dict:
    """One potency value with everything needed to cite it. A bare number cannot
    justify a verdict; the target and the organism are part of the claim, and
    the assay and the paper are what a reader opens to check it. Both ids were
    already fetched (ACTIVITY_FIELDS); a record without one gives None."""
    return {"pchembl": pchembl, "type": standard_type, "target": target["pref_name"],
            "organism": target["organism"], "target_chembl_id": target["target_chembl_id"],
            "assay_chembl_id": activity.get("assay_chembl_id"),
            "document_chembl_id": activity.get("document_chembl_id")}


def _rank_key(won: tuple) -> tuple:
    """Where one winning record sorts: strongest first, and a total order.

    Deterministic on purpose, in the style of _approved_drug_in_own_class:
    highest pChEMBL first, then the lowest ChEMBL assay id among equals, then the
    target id. A strict `p > best[0]` left the tie to whichever record ChEMBL
    returned first, and `sorted(key=-p)` is stable, so its order on a tie was
    response order too.

    That was invisible while a citation was a bare number -- same value, same
    target -- and is not invisible now that it carries the assay and the paper.
    Measured over the cache: 85 of the 704 committed citations (61 poppy, 24
    foxglove) are one of several records tied at their target's maximum, and 35
    of those ties span two or more DOCUMENTS -- foxglove's `CNP0166169.1` and
    `CNP0229114.3` at 6.3 against CHEMBL4838 are the sharp case. The file names
    one tied record as the source, so the choice has to be reproducible from the
    same cache rather than taken from the order a response happened to arrive in.
    """
    p, _typ, t, a = won
    assay = a.get("assay_chembl_id")
    # A record with no assay id sorts LAST among equals, not first: an empty
    # string would sort below every real id and so would hand every tie to the
    # one citation a reader cannot open.
    return (-p, assay is None, assay or "", t["target_chembl_id"])


def _form_stats(form: dict, targets: dict[str, dict]) -> dict:
    """One ChEMBL entry's numbers over SINGLE PROTEIN targets only."""
    mol, acts = form["molecule"], form.get("activities")
    # ChEMBL sends max_phase as a string. It is coerced to a number here, at the
    # boundary, so that the class-level max() and every >= 4 comparison
    # downstream are numeric: max() over the strings "10" and "4.0" compares
    # lexicographically and answers "4.0", which is the wrong form's phase.
    phase = mol.get("max_phase")
    out = {"chembl_id": mol["molecule_chembl_id"], "pref_name": mol.get("pref_name"),
           "max_phase": None if phase is None else float(phase),
           "first_approval": mol.get("first_approval"),
           "inchi_key": (mol.get("molecule_structures") or {}).get("standard_inchi_key")}
    if acts is None or not form.get("complete", True) or any(
            a.get("target_chembl_id") and a["target_chembl_id"] not in targets for a in acts):
        out["answered"] = False
        return out
    type_counts: Counter = Counter()
    protein_acts = []
    for a in acts:
        t = targets.get(a.get("target_chembl_id") or "")
        ttype = t["target_type"] if t else "UNKNOWN"
        type_counts[ttype] += 1
        if ttype == "SINGLE PROTEIN":
            protein_acts.append((a, t))
    best: dict[str, tuple] = {}
    # The same reduction, over developed assays only: the strongest number a
    # compound has is often a screening readout, and the two must stay apart.
    best_quantified: dict[str, tuple] = {}
    species_by_target: dict[str, str] = {}
    assay_type_counts: Counter = Counter()
    screening_pchembls: list[float] = []
    for a, t in protein_acts:
        tid = t["target_chembl_id"]
        typ = a.get("standard_type")
        bucket = ("screening" if typ == SCREENING_TYPE else
                  "undeclared" if typ is None else "quantified")
        species_by_target[tid] = SPECIES_BUCKETS.get(t.get("organism"), "other")
        assay_type_counts[bucket] += 1
        if a.get("pchembl_value"):
            p = float(a["pchembl_value"])
            # The winning record, not just its number: the citation's assay and
            # paper come from it. Compared on _rank_key, so a tie at the maximum
            # is broken explicitly rather than by response order.
            won = (p, typ, t, a)
            if tid not in best or _rank_key(won) < _rank_key(best[tid]):
                best[tid] = won
            if bucket == "screening":
                screening_pchembls.append(p)
            elif bucket == "quantified" and (tid not in best_quantified
                                             or _rank_key(won) < _rank_key(best_quantified[tid])):
                best_quantified[tid] = won
    ranked = sorted(best.values(), key=_rank_key)
    out.update({
        "answered": True,
        "records_all": len(acts),
        "records_single_protein": len(protein_acts),
        "proteins_tested": sorted({t["target_chembl_id"] for _a, t in protein_acts}),
        "best_by_target": {t["target_chembl_id"]: (p, typ) for p, typ, t, _a in ranked},
        "best_quantified_by_target": {t["target_chembl_id"]: _citation(p, typ, t, a)
                                      for p, typ, t, a in best_quantified.values()},
        "top_screening_pchembl": max(screening_pchembls, default=None),
        "species_by_target": species_by_target,
        "assay_type_counts": dict(assay_type_counts),
        "top_pchembl": ranked[0][0] if ranked else None,
        "ranked": [{"pchembl": p, "type": typ, "target": t["pref_name"],
                    "organism": t["organism"], "target_chembl_id": t["target_chembl_id"],
                    "assay_chembl_id": a.get("assay_chembl_id"),
                    "document_chembl_id": a.get("document_chembl_id"),
                    "uniprot": [k["accession"] for k in t.get("target_components", [])
                                if k.get("accession")]}
                   for p, typ, t, a in ranked],
        "excluded_target_types": dict(type_counts),
    })
    return out


def measured_activity(chembl: dict, targets: dict[str, dict]) -> dict:
    """What has actually been observed. Raw counts over single proteins, never a score.

    For a connectivity class this aggregates over every ChEMBL form sharing the
    skeleton and reports the range across them, because which isomer COCONUT's
    record refers to is not known.
    """
    if chembl["match"] == "not in ChEMBL":
        # ChEMBL answered: the structure is not there. See _zero_aggregates.
        return {"state": "no ChEMBL record", "evidence_level": None, "forms": [],
                "aggregates": _zero_aggregates()}
    if chembl["match"] == "lookup failed" or not chembl["forms"]:
        # Whichever service refused is named, from step3_molecules' own record of
        # it. Defaults to ChEMBL only for a record written before that was kept.
        return {"state": present.outage_state(chembl.get("database") or "ChEMBL"),
                "evidence_level": None, "forms": []}
    stats = [_form_stats(f, targets) for f in chembl["forms"]]
    if not all(s["answered"] for s in stats):
        # This one is always ChEMBL: the forms are known and it is the activity
        # paging in step 3c that did not complete.
        return {"state": present.outage_state("ChEMBL"),
                "evidence_level": chembl["evidence_level"],
                "forms": [{k: s.get(k) for k in ("chembl_id", "pref_name", "max_phase")}
                          for s in stats]}

    answered = [s for s in stats]
    union_proteins = {tid for s in answered for tid in s["proteins_tested"]}
    best: dict[str, tuple] = {}
    for s in answered:
        for tid, (p, typ) in s["best_by_target"].items():
            if tid not in best or p > best[tid][0]:
                best[tid] = (p, typ, s["chembl_id"])
    potent = {tid for tid, v in best.items() if v[0] >= POTENT}
    # The same reduction again, over the three new per-form maps. Each is keyed
    # by target, so a protein two forms both tested is counted once and keeps
    # the stronger of the two numbers; record counts are summed instead.
    best_quantified: dict[str, dict] = {}
    species_by_target: dict[str, str] = {}
    assay_types: Counter = Counter(dict.fromkeys(ASSAY_TYPE_KEYS, 0))
    for s in answered:
        for tid, cite in s["best_quantified_by_target"].items():
            if tid not in best_quantified or cite["pchembl"] > best_quantified[tid]["pchembl"]:
                best_quantified[tid] = cite
        species_by_target.update(s["species_by_target"])
        assay_types.update(s["assay_type_counts"])
    top_quantified = max(best_quantified.values(), key=lambda c: c["pchembl"],
                         default=None)
    top_screening = max((s["top_screening_pchembl"] for s in answered
                         if s["top_screening_pchembl"] is not None), default=None)
    species = Counter(species_by_target.values())
    class_phase = max((s["max_phase"] for s in answered if s["max_phase"] is not None),
                      default=None)
    ranked_all = sorted(
        ({**r, "form": s["chembl_id"]} for s in answered for r in s["ranked"]),
        key=lambda r: -r["pchembl"])
    seen_targets: set[str] = set()
    ranked = [r for r in ranked_all
              if not (r["target_chembl_id"] in seen_targets
                      or seen_targets.add(r["target_chembl_id"]))]
    excluded: Counter = Counter()
    for s in answered:
        excluded.update(s["excluded_target_types"])
    records = sum(s["records_all"] for s in answered)
    protein_records = sum(s["records_single_protein"] for s in answered)
    state = ("measured" if protein_records else
             "records exist, none on a single protein" if records else
             "in ChEMBL, nothing measured")
    return {
        "state": state,
        "evidence_level": chembl["evidence_level"],
        "records_all": records,
        "records_single_protein": protein_records,
        "proteins_tested": len(union_proteins),
        "proteins_with_potency": len(best),
        "proteins_at_1uM_or_better": len(potent),
        "screening_only": bool(best) and all(v[1] == SCREENING_TYPE for v in best.values()),
        "top_is_screening": bool(ranked) and ranked[0]["type"] == SCREENING_TYPE,
        # Ten, not three: three shows a result, ten shows whether the activity
        # clusters on related proteins or scatters across unrelated ones.
        "best": ranked[:10],
        "max_phase": class_phase,
        # Everything the verdict was computed from, so the page can justify
        # itself from committed data alone. Deliberately NOT combined into a
        # score: drug-likeness and measured activity are different claims, and a
        # screening readout is weaker evidence than a developed assay.
        # Same keys as _zero_aggregates(), always -- see the invariant there.
        "aggregates": {
            "single_protein_targets": len(union_proteins),
            "with_pchembl": len(best),
            "at_1uM_or_better": len(potent),
            "best_quantified": top_quantified,
            "best_screening_pchembl": top_screening,
            "species": {k: species.get(k, 0) for k in SPECIES_KEYS},
            "assay_types": {k: assay_types[k] for k in ASSAY_TYPE_KEYS},
            "class_contains_approved_drug": class_phase is not None and class_phase >= 4,
        },
        "forms": [{"chembl_id": s["chembl_id"], "pref_name": s["pref_name"],
                   "max_phase": s["max_phase"], "first_approval": s["first_approval"],
                   "inchi_key": s["inchi_key"], "records_single_protein":
                   s["records_single_protein"], "proteins_tested": len(s["proteins_tested"]),
                   "top_pchembl": s["top_pchembl"],
                   "proteins_at_1uM_or_better": sum(
                       1 for p, _t in s["best_by_target"].values() if p >= POTENT)}
                  for s in answered],
        "excluded_target_types": {k: v for k, v in excluded.items() if k != "SINGLE PROTEIN"},
    }


# --------------------------------------------------------------------- step 4
UNIPROT_SEARCH = "https://rest.uniprot.org/uniprotkb/search"
UNIPROT_FIELDS = "accession,id,protein_name,gene_primary,organism_name,cc_function,xref_reactome"


def step4_uniprot(targets: dict[str, dict]) -> dict:
    """What are the single-protein targets, exactly? UniProt answers; ChEMBL's
    pref_name is a label, not an identity. Only SINGLE PROTEIN targets are asked
    about -- a cell line or an organism has no accession to ask with."""
    accessions = sorted({k["accession"] for t in targets.values()
                         if t["target_type"] == "SINGLE PROTEIN"
                         for k in t.get("target_components", []) if k.get("accession")})
    out: dict[str, dict] = {}
    # Accessions UniProt did not answer for.
    #
    # `(data or {})` swallowed a failed batch here exactly as it did in step 3b:
    # the proteins did not arrive, `returned` came out short, and the page then
    # rendered the shortfall as "NOT RESOLVED (obsolete or merged)" -- telling a
    # reader the accession is dead when UniProt had simply not answered. That is
    # a failure reported as absence of data, which is the one rule this project
    # is built on. They are counted apart now, and said apart.
    unanswered: list[str] = []
    for i in range(0, len(accessions), 50):
        batch = accessions[i:i + 50]
        q = urllib.parse.quote(" OR ".join(f"accession:{a}" for a in batch))
        data = fetch("4", "UniProt", f"{UNIPROT_SEARCH}?query={q}&size=500"
                     f"&fields={UNIPROT_FIELDS}&format=json")
        if data is None or not answered(data, "results"):
            # Review C3. `data is None` was handled by 696c8a4; `data == {}` was
            # not. `data.get("results", [])` yielded nothing, the batch was not
            # added to `unanswered`, and present.py's shortfall arithmetic then
            # reported up to 50 live, reviewed accessions as "NOT RESOLVED
            # (obsolete or merged)" -- the exact sentence 696c8a4's own comment
            # calls out, reached through the other door.
            unanswered.extend(batch)
            continue
        for r in data["results"]:
            names = r.get("proteinDescription", {}).get("recommendedName", {})
            function = next((t["value"] for c in r.get("comments", [])
                             if c.get("commentType") == "FUNCTION"
                             for t in c.get("texts", [])), None)
            out[r["primaryAccession"]] = {
                "accession": r["primaryAccession"],
                "entry": r.get("uniProtkbId"),
                "name": names.get("fullName", {}).get("value"),
                "gene": next((g.get("geneName", {}).get("value")
                              for g in r.get("genes", [])), None),
                "organism": r.get("organism", {}).get("scientificName"),
                "reviewed": r.get("entryType", "").startswith("UniProtKB reviewed"),
                "function": function,
                "reactome": [x["id"] for x in r.get("uniProtKBCrossReferences", [])
                             if x.get("database") == "Reactome"],
                "record": f"https://www.uniprot.org/uniprotkb/{r['primaryAccession']}",
            }
    return {"proteins": out, "asked_about": len(accessions), "unanswered": sorted(unanswered)}


# ------------------------------------------------------------------- verdicts
# The eight verdict strings verdict() can return, each with the gloss a reader
# sees beside it. Both live in present.py, with every other user-visible string,
# and are re-exported here because the keys are this function's contract: a
# verdict string verdict() returns and present.VERDICTS does not hold renders as
# a bare label. Nothing in them says a compound will work as a drug; the
# strongest thing any of them says is "already investigated" or "worth
# investigating".
VERDICTS = present.VERDICTS

# Every headline is one sentence: the verdict in words, an em dash, then the
# numbers that triggered it. It is the primary verdict line both readers show, so
# it is copy, not a log line, and it keeps three rules. No headline claims a
# compound will work as a drug. Drug-likeness and measured activity never share a
# sentence, because they are different claims and must never read as one score.
# "No data", "no activity" and "a database was down" are three different
# sentences, never one. The dash itself is present.py's, with the rest of the
# copy, and is re-exported here because the headlines are built in this file.
DASH = present.DASH


def _headline_counts(m: dict) -> tuple[int, int, int]:
    """The three counts a headline quotes: single proteins tested, how many carry
    a potency value, how many reach 1 uM.

    Read from "aggregates" when it is there and from the fields beside it when it
    is not. The two hold the same three numbers by construction -- see
    measured_activity -- and "aggregates" is absent both on the outage paths (the
    invariant at _zero_aggregates) and from every result file written before it
    existed, which verdict() is still re-run over.
    """
    agg = m.get("aggregates") or {}
    return (agg.get("single_protein_targets", m.get("proteins_tested") or 0),
            agg.get("with_pchembl", m.get("proteins_with_potency") or 0),
            agg.get("at_1uM_or_better", m.get("proteins_at_1uM_or_better") or 0))


def _counts_phrase(n: int, k: int) -> str:
    """The two counts every measured headline opens with, as in: 165
    single-protein targets, 39 with potency values. Singular when a count is 1,
    because one target is the common case in this data and "1 single-protein
    targets" is a log line, not a sentence."""
    return (f"{present.agree(n, 'single-protein target')}, "
            f"{k} with {'a potency value' if k == 1 else 'potency values'}")


def _strongest_phrase(m: dict) -> str:
    """The top record in words, or "" when there is none.

    A standard_type ChEMBL left unset is reported as unstated. An undeclared
    readout is neither a screening campaign nor an assay built for the target, and
    a headline may not promote it to either.
    """
    if not m.get("best"):
        return ""
    b = m["best"][0]
    typ = b.get("type")
    if typ == SCREENING_TYPE:
        how = "from a screening readout, not an assay built for that target"
    elif typ is None:
        how = "from a record whose assay class ChEMBL does not state"
    else:
        how = f"from a{'n' if typ[:1].upper() in 'AEIOU' else ''} {typ} assay"
    return f"strongest pChEMBL {b['pchembl']} {how}"


# The four kinds of nothing, classified ONCE, as matched pairs: one state in, a
# matched (lead, caveat) out. The table is present.py's, with the rest of the
# copy, and is re-exported here because this file's _no_data_sentences is what
# reads it to build a headline. present.caveats_beside reads the same table from
# the other end, so that a caveat and the lead it was written as the partner of
# are never printed one under the other, saying the same thing twice.
NO_DATA_SENTENCES = present.NO_DATA_SENTENCES


def _no_data_sentences(m: dict) -> tuple[str, str]:
    """The lead clause and the caveat for one activity dict, as a matched pair.

    An unclassified state raises instead of falling through to a default. A new
    state in measured_activity() has to come here and declare both sentences; a
    loud KeyError in a chain run is far cheaper than a plausible English sentence
    about data nobody has classified.
    """
    state = m["state"]
    if state not in NO_DATA_SENTENCES:
        raise KeyError(f"activity state {state!r} has no entry in NO_DATA_SENTENCES: "
                       f"declare its lead clause and its caveat together")
    return NO_DATA_SENTENCES[state]


def _no_data_phrase(m: dict) -> str:
    """The numbers after the dash, for the same four states. Keyed off the same
    classification -- an unclassified state raises in _no_data_sentences before
    this is reached, so there is no fallthrough here either."""
    n, _k, _p = _headline_counts(m)
    state = m["state"]
    if state == "measured":
        return (f"{present.agree(n, 'single-protein target')} tested and not one record "
                f"carries a potency value")
    if state == "no ChEMBL record":
        return "this structure is not in ChEMBL, so nothing has been measured on it"
    if state == "in ChEMBL, nothing measured":
        return "this structure is in ChEMBL and carries no activity records at all"
    records = m.get("records_all") or 0
    if records == 1:
        return "the one activity record ChEMBL holds is not against a single protein"
    return f"{records} activity records exist and none of them is against a single protein"


# The four kinds of nothing, as a few words per row. The table is present.py's,
# beside NO_DATA_SENTENCES and keyed on exactly the same `activity["state"]`
# values, with the rest of the reader-facing copy; it is re-exported here
# because this file's `no_potency_reason` is what reads it to put the reason on
# a row.
NO_POTENCY_REASONS = present.NO_POTENCY_REASONS


def no_potency_reason(m: dict) -> str:
    """The short per-row reason a no-potency row has no potency, for one activity dict.

    An unclassified state raises, as _no_data_sentences does: a loud KeyError is
    cheaper than a plausible reason about data nobody has classified.
    """
    state = m["state"]
    if state not in NO_POTENCY_REASONS:
        raise KeyError(f"activity state {state!r} has no entry in NO_POTENCY_REASONS: "
                       f"declare which kind of no potency it is")
    return NO_POTENCY_REASONS[state]


def _drug_likeness_because(d: dict, drug_like: bool) -> list[str]:
    """The `because` line about shape for a no-potency row, selected on the same
    predicate the verdict uses, and naming whichever criterion disqualified it.

    The verdict keys on all three criteria; a line keyed on QED alone called a
    PAINS-matching row "drug-like shape" beneath a NOT DRUG-LIKE verdict.
    """
    if drug_like:
        return [f"drug-like shape: QED {d['qed']}, "
                f"{present.agree(d['lipinski_violations'], 'Lipinski violation')}"]
    low_qed = d["qed"] < 0.5
    if low_qed and d["lipinski_violations"] == 0 and not d["pains"]:
        return [f"QED {d['qed']} is low; shape is not promising either"]
    why = []
    if d["lipinski_violations"]:
        why.append(present.agree(d["lipinski_violations"], "Lipinski violation"))
    if d["pains"]:
        why.append(f"PAINS match ({', '.join(d['pains'])})")
    if low_qed:
        why.append(f"QED {d['qed']} is low")
    return ["not drug-like: " + "; ".join(why)]


def _approved_drug_in_own_class(m: dict) -> str | None:
    """The approved drug in THIS compound's own ChEMBL connectivity class, named
    from its own forms, or None.

    `aggregates.class_contains_approved_drug` is the authority on whether there is
    one -- it is computed from the same forms, at the same time as the rest of the
    aggregates -- and this picks the form to name. Read tolerantly, because
    verdict() is also re-run over activity dicts that predate `aggregates`; the
    flag is `max(form max_phase) >= 4` by construction, so the fallback is exact,
    not an approximation.

    Deterministic on purpose: earliest approval first, then ChEMBL id. A result
    file has to regenerate byte for byte from the same cache, so a sentence may
    not depend on dict iteration order.
    """
    agg = m.get("aggregates")
    forms = [f for f in m.get("forms") or []
             if f.get("max_phase") is not None and float(f["max_phase"]) >= 4]
    if agg is not None and not agg.get("class_contains_approved_drug"):
        return None
    if not forms:
        return None
    f = min(forms, key=lambda f: (f.get("first_approval") or 9999, f["chembl_id"]))
    return f"{f.get('pref_name') or '(no name)'} ({f['chembl_id']})"


def _family_drug(c: dict, drug_skeletons: dict[str, str]) -> str | None:
    """The approved drug this compound is a relative of, named, or None.

    Two sources, deliberately a UNION rather than a replacement, because neither
    contains the other and each catches cases the other cannot:

      drug_skeletons              built from COCONUT skeleton prefixes, and only
                                  from *exact*-match members at phase >= 4 (see
                                  run_chain). It sees families whose approved
                                  member this compound's own ChEMBL class does
                                  not contain -- 14 compounds in poppy.
      class_contains_approved_drug this compound's own ChEMBL connectivity class,
                                  whatever matched it. It sees families whose only
                                  exact member has no phase, so run_chain never
                                  registered them -- 2 compounds in poppy.

    Review C1: buprenorphine (CNP0079857.4) stored
    `class_contains_approved_drug: true` and an approved BUPRENORPHINE form at
    phase 4.0 beside a pChEMBL 10.4 skeleton verdict, and shipped with no mark,
    because CNP0079857's only exact member (CNP0079857.5) has max_phase None. A
    compound whose own record says its class contains an approved drug may not
    ship unmarked. Sourcing the mark from the flag ALONE would have been a
    regression: it would drop the mark from the 14 compounds the skeleton source
    is the only witness for.

    `drug_skeletons` is preferred when both answer, so the family keeps one name
    across its members. It is NOT widened here: it also decides PRECURSOR TO A
    KNOWN DRUG, and widening it would move compounds between verdicts.
    """
    skeleton = c["identifier"].split(".")[0]
    if skeleton in drug_skeletons:
        return drug_skeletons[skeleton]
    return _approved_drug_in_own_class(c["activity"])


# The verdicts that do NOT carry the family mark, and the reason each is exempt.
#
#   APPROVED DRUG   the compound IS an approved drug -- in the usual case the one
#                   its own family is named for -- so "NOT a new lead" would be a
#                   tautology about itself, and the verdict says the stronger
#                   thing already.
#   NO VERDICT      an outage. It makes no claim about the compound at all, and
#                   the family mark is a claim.
#
# Every other verdict carries the mark whenever _family_drug names a drug. The
# set is read at verdict()'s SINGLE exit, which is what makes that unconditional
# rather than aspirational: see the docstring there.
MARK_EXEMPT_VERDICTS = frozenset({"APPROVED DRUG", "NO VERDICT"})


def verdict(c: dict, drug_skeletons: dict[str, str]) -> dict:
    """Assign one verdict and list, in plain terms, what it rests on.

    Confidence rule: connectivity-only evidence cannot reach the top tier. It
    can say the skeleton has measured activity. It cannot say this compound does.

    ONE EXIT, and that is structural rather than stylistic. The branch table is
    `chosen()` below, and every return in it carries ONLY the caveats that branch
    itself adds. The caveats shared by every verdict and the family mark are put
    in front of them here, once, after the table has picked a branch.

    The shape this replaced built the mark once and then wrote
    `caveats + not_a_new_lead` inside each branch that remembered to. Four
    branches in turn did not, and each omission shipped: buprenorphine's
    SKELETON row (a3c69da), deslanoside as a probable artifact (1e7264a), the 16
    artifact rows (8858880), and MEASURED, NOT ACTIVE wording the mark for itself
    (1b29f09). The final review then found two more -- PRECURSOR TO A KNOWN DRUG,
    live on all 8 committed rows in both plants, and NOTHING MEASURED, latent --
    and named the cause: a `verdict()` return reached above the unconditional
    mark. A branch added to `chosen()` now inherits the mark; it cannot be added
    above it, because there is nothing above it to be added above.
    """
    d, m, ch = c["drug_likeness"], c["activity"], c["chembl"]
    skeleton = c["identifier"].split(".")[0]
    exact = ch["match"] == "exact"
    because: list[str] = []
    caveats: list[str] = []

    n, k, p = _headline_counts(m)
    counts, strongest = _counts_phrase(n, k), _strongest_phrase(m)

    # The family mark is unconditional. A compound whose skeleton family already
    # contains an approved drug is NOT a new lead even when its own evidence is
    # the strongest in the run, because this tool exists to find compounds that
    # are not drugs yet. Every verdict reachable with a drug-family skeleton
    # therefore carries it, in the same words and the same field, so it cannot be
    # stated on one verdict and quietly dropped on another. The two exceptions
    # are named in MARK_EXEMPT_VERDICTS, with the reason for each.
    #
    # Which drug, and whether there is one, comes from _family_drug -- never from
    # `drug_skeletons` alone, which review C1 showed misses a family whose only
    # exact member carries no phase.
    family_drug = _family_drug(c, drug_skeletons)
    not_a_new_lead = ([f"NOT a new lead: skeleton family {skeleton} already contains an approved "
                       f"drug ({family_drug}), so this is a relative of a developed "
                       f"compound, not an untouched one"] if family_drug else [])

    # Things that make measured activity untrustworthy, tested before it is believed.
    # Each reason carries the clause the headline ends with, so the sentence a
    # reader sees first always names the trigger that leads `because`. The
    # screening clause is the only one that mentions an assay class, and it is
    # reached only when every potency value really is a screening readout.
    artifact: list[str] = []
    tails: list[str] = []
    if d["pains"]:
        artifact.append(f"PAINS substructure ({d['pains'][0]}): known to produce "
                        f"apparent activity in many unrelated assays")
        tails.append(f"and a PAINS substructure ({d['pains'][0]}) that produces apparent "
                     f"activity in unrelated assays")
    if m.get("screening_only"):
        artifact.append("every potency value is a 'Potency' screening readout, not a "
                        "concentration-response assay built for this target")
        tails.append("best value from a screening assay")
    if m.get("proteins_at_1uM_or_better", 0) >= PROMISCUOUS_PROTEINS:
        potent = present.agree(m["proteins_at_1uM_or_better"], "unrelated single protein")
        artifact.append(f"potent against {potent} at 1 uM or better, which is implausible "
                        f"for one mechanism")
        tails.append(f"{p} of them at 1 uM or better, implausible for one mechanism")
    if m.get("top_is_screening"):
        caveats.append("the highest-potency record is a screening 'Potency' readout; "
                       "a developed assay for that target would carry more weight")
    if not exact and ch["match"] == "connectivity class":
        caveats.append(f"COCONUT's stereochemistry for this entry is not in ChEMBL; "
                       f"{present.agree(ch.get('forms_in_chembl'), 'form', 'share')} the "
                       f"connectivity block and the evidence below is the range across all of "
                       f"them, not one isomer's")

    # Three different things, deliberately not collapsed:
    #   tested      ChEMBL has records against single proteins
    #   quantified  at least one of them carries a potency value
    #   potent      at least one of those reaches 1 uM
    tested = m["state"] == "measured"
    quantified = tested and m.get("proteins_with_potency", 0) > 0
    if tested:
        because.append(f"{present.agree(m['proteins_tested'], 'single protein')} tested, "
                       f"{m['proteins_with_potency']} with a potency value, "
                       f"{m['proteins_at_1uM_or_better']} at 1 uM or better")
        if m["best"]:
            b = m["best"][0]
            because.append(f"strongest: pChEMBL {b['pchembl']} {b['type']} against "
                           f"{b['target']} [{b['organism']}]")
    measured = quantified
    # `strong` is computed HERE, above the whole branch table, because the
    # APPROVED DRUG branch and the artifact branch both need it. It used to be
    # computed between the two, and the approval branch therefore tested
    # `measured` -- a weaker claim than either branch means. See R-W3 below.
    strong = measured and m["proteins_at_1uM_or_better"] > 0
    # Drug-like is the three stored criteria and nothing else, and it is computed
    # HERE, above the branch table, for the same reason `strong` is: two branches
    # need it. The MEASURED ACTIVITY, NOT A DRUG branch said "drug-like shape"
    # keyed on nothing at all, so three committed rows -- CNP0280265.1 (QED 0.1,
    # 3 Lipinski violations), CNP0329233.2 and CNP0150344.1 -- carried that
    # sentence on a page about a compound this build calls not drug-like. One
    # predicate, read by both branches, cannot disagree with itself.
    drug_like = (d["lipinski_violations"] == 0 and not d["pains"] and d["qed"] >= 0.5)

    def chosen() -> dict:
        """Which verdict this compound earns, and the caveats THAT verdict adds.

        The branch table, and the only place a verdict string is decided. Every
        return carries its own caveats ALONE: the caveats shared by every verdict
        and the family mark are prefixed by the caller, once, so that a branch
        added here cannot be added above the mark. See verdict()'s docstring.
        """
        # An outage first, and before anything reads `aggregates`: none exist on
        # this path and none are read, because zeros here would assert knowledge
        # we do not have (see _zero_aggregates for the invariant). The database
        # named is the one that refused -- see present.outage_state.
        #
        # NO VERDICT ships exactly the one caveat below. That is enforced at the
        # exit, which drops the shared caveats on an outage, and NOT by any
        # property of this record: the comment here used to claim `match` is
        # always "lookup failed" on an outage, which is false -- a step-3c
        # outage keeps a connectivity-class match, and the stereochemistry
        # caveat therefore fired on a row with no evidence (review N1). A
        # comment asserting a property the code does not have is the pathology
        # R-W3 was about, so this one states where the property is enforced.
        if present.is_outage(m["state"]):
            down = present.outage_database(m["state"])
            return {"verdict": "NO VERDICT",
                    "headline": f"No verdict {DASH} {down} did not answer for this compound, "
                                f"so there is nothing to report either way: an outage, not a "
                                f"finding.",
                    "because": [f"{down} did not answer for this compound"],
                    "caveats": ["this is an outage, not a finding"]}

        # APPROVED DRUG comes FIRST, ahead of the artifact heuristic.
        #
        # Review of the foxglove run: deslanoside (CNP0116456.1) is an exact ChEMBL
        # match at max_phase 4.0 -- a cardiac glycoside in clinical use -- and it
        # shipped as "Probable assay artifact", because its only two potency values
        # are screening readouts and the artifact branch used to be tested first. A
        # medicine was described to a reader as probably an artifact.
        #
        # The heuristic exists to catch compounds that LOOK active and are not. An
        # exact structure match at phase 4 is not such a compound: it is a drug, and
        # a promiscuous or screening-only measured profile does not make it otherwise.
        # So approval decides the verdict, and the artifact signal is demoted to a
        # caveat rather than discarded -- the same move this file makes everywhere
        # else, and it keeps the information without the false headline.
        #
        # Gated on `artifact and strong`, which is exactly the predicate that
        # produces the artifact verdict, so no row gains a caveat that would not
        # have had the verdict.
        #
        # It read `artifact and measured` until the final review (R-W3). That was
        # the artifact predicate when 1e7264a wrote this comment, and 8858880 then
        # narrowed the artifact verdict to `artifact and strong` without narrowing
        # the gate -- so the comment's verification claim stopped holding, and an
        # approved drug that was `measured and not strong` would gain a caveat
        # reading "this qualifies the measured evidence below" on a row where
        # nothing reached 1 uM, i.e. implying a positive for the signal to account
        # for where branch 4 is careful to say there is none.
        #
        # Measured over both committed plants: poppy's ten approved compounds all
        # have an empty `artifact`, and foxglove's one approved row with an
        # artifact signal (deslanoside, CNP0116456.1) is `strong`, so it keeps the
        # caveat and no row moves. Verified, not assumed -- and this time the
        # predicate under test is the one the comment names.
        phase = m.get("max_phase")
        if exact and phase is not None and float(phase) >= 4:
            year = m["forms"][0]["first_approval"] if m["forms"] else None
            return {"verdict": "APPROVED DRUG",
                    "headline": f"Approved drug {DASH} an exact structure match to ChEMBL at max "
                                f"phase {phase}"
                                + (f", first approved {year}." if year else "."),
                    "because": [f"ChEMBL max_phase {phase}"
                                + (f", first approved {year}" if year else "")]
                    + because,
                    "caveats": ([f"this qualifies the measured evidence below and not the "
                                 f"approval: {reason}" for reason in artifact]
                                if strong else [])}

        # PROBABLY AN ASSAY ARTIFACT requires `strong`, not merely `measured`.
        #
        # The Task 11 collision analysis of the foxglove run: 16 committed rows -- 9
        # foxglove, 7 poppy -- read "Probable assay artifact" while nothing about
        # them reached 1 uM. Leucosceptoside A's entire measured record is one 4.72
        # IC50 against Protein kinase C alpha, about 19 uM; Gitoxigenin and phthalic
        # acid have no quantified value at all, only screening readouts.
        #
        # The heuristic exists to explain away an APPARENT POSITIVE -- a compound
        # that looks active and probably is not. Where nothing reached 1 uM there is
        # no apparent positive to explain away, so the label asserts an event that
        # never happened. Worse, it takes from these rows the claim they did earn:
        # they were tested and they were not active. "no data", "no activity" and
        # "an outage" are three distinct claims in this tool, and these 16 rows were
        # being denied the middle one.
        #
        # So the artifact signal is demoted to a caveat on MEASURED, NOT ACTIVE
        # rather than discarded -- the same move 1e7264a made for approval. The
        # caveat says the signal is recorded and NOT applied, and says why, so it
        # cannot be read as "this compound looked active". The family mark travels
        # with the row unchanged: MEASURED, NOT ACTIVE emits the same
        # `not_a_new_lead` string this branch does, so a row crossing between them
        # keeps the identical sentence. (It did not when this comment was first
        # written -- that branch worded the mark for itself, which review ruled a
        # regression; see the note on the branch below.)
        if artifact and strong:
            return {"verdict": "PROBABLY AN ASSAY ARTIFACT",
                    "headline": f"Probable assay artifact {DASH} {counts}, {tails[0]}.",
                    "because": artifact + because, "caveats": []}

        if measured and not strong:
            # Something WAS measured, and it was weak. Calling this "nothing
            # measured" would be false; it is a negative result, which is a result.
            return {"verdict": "MEASURED, NOT ACTIVE",
                    "headline": f"Measured and not active {DASH} {counts}, none reaching 1 uM: "
                                f"a negative result, not missing data.",
                    "because": because + ["potency values exist but none reaches 1 uM"],
                    # The family mark is the SAME STRING here as on every other verdict
                    # that can carry one -- `not_a_new_lead`, built once above from
                    # _family_drug.
                    #
                    # This branch used to word it for itself: "skeleton family X does
                    # contain an approved drug (Y), so this may be a less active
                    # relative of it". Review of Task 12 ruled that a regression, and
                    # it is right. "NOT a new lead" is load-bearing wording, not a
                    # label: it is the one categorical conclusion a reader needs, that
                    # this is not a fresh discovery. The replacement hedged twice --
                    # "may be", "less active" -- and dropped it, and the mark exists
                    # precisely to survive a row whose own evidence reads encouragingly.
                    # The comment at the top of this function says every verdict
                    # reachable with a drug-family skeleton carries the mark "in the
                    # same words and the same field"; until now this branch was the one
                    # place that was not true.
                    #
                    # The weaker reading is kept, because it IS true of a row that was
                    # measured and not active and it is not true of the others -- but
                    # as a second caveat after the mark, never instead of it. It names
                    # the negative result it rests on, so it cannot be read as the
                    # compound having looked active.
                    "caveats": ([f"nothing measured here reached 1 uM, so it may be a less "
                                 f"active relative of {family_drug}"] if family_drug else [])
                    # The demoted artifact signal, beside the verdict and not behind a
                    # click. It is gated on `artifact`, which only the rows that used
                    # to carry the artifact verdict can satisfy here, so no existing
                    # MEASURED, NOT ACTIVE row gains an artifact sentence.
                    #
                    # "no positive result for it to account for", not "no apparent
                    # activity for it to explain away", which is what this said until
                    # review read the whole sentence: the PAINS reason ends "known to
                    # produce apparent activity in many unrelated assays", so the two
                    # clauses used the same phrase to mean the compound and to mean
                    # the substructure class, and looked like a contradiction. The
                    # claim is unchanged -- the signal describes what the class does
                    # in general, and here there is no positive for it to be about.
                    + [f"recorded, not applied; nothing here reached 1 uM, so there is no "
                       f"positive result for it to account for: {reason}"
                       for reason in artifact]}

        if strong and exact:
            # The headline reports what was measured and nothing else: the QED below
            # is a separate claim about shape and the two never share a sentence.
            return {"verdict": "MEASURED ACTIVITY, NOT A DRUG",
                    "headline": f"Already investigated, not developed into a drug {DASH} "
                                f"{counts}, {p} at 1 uM or better"
                                + (f"; {strongest}." if strongest else "."),
                    # The same helper, on the same predicate, as the no-potency
                    # branch below: a row that is not drug-like names its
                    # disqualifier instead of being told it has drug-like shape.
                    "because": because + _drug_likeness_because(d, drug_like),
                    "caveats": ["worth investigating. Not a claim that it works."]}

        if strong:  # connectivity class only: skeleton level, never compound level
            return {"verdict": "SKELETON HAS MEASURED ACTIVITY",
                    "headline": f"The skeleton has measured activity, this isomer is "
                                f"unverified {DASH} measured across "
                                f"{present.agree(len(m['forms']), 'ChEMBL form')} sharing "
                                f"the {skeleton} connectivity block: {counts}, {p} at 1 uM "
                                f"or better"
                                + (f"; {strongest}." if strongest else "."),
                    # The clause is built in present.py, with the rest of the copy:
                    # it is stored here but printed to a reader, and it used to
                    # interpolate a form with no potency value as "top pChEMBL None".
                    "because": [f"the {skeleton} connectivity class has measured activity"]
                    + because + [present.per_form_clause(m["forms"])],
                    "caveats": ["cannot reach the top tier: which isomer this record refers "
                                "to is unknown"]}

        # Nothing quantitative was observed. Say exactly which kind of nothing it is:
        # tested-without-a-number is not the same as never looked at.
        nothing = (f"tested against {present.agree(m['proteins_tested'], 'single protein')}, but "
                   f"not one record carries a potency value" if tested else m["state"])
        # The pair first: an unclassified state raises here, before any sentence about
        # it has been built. Both verdicts below quote `phrase` for the numbers.
        lead, no_data_caveat = _no_data_sentences(m)
        phrase = _no_data_phrase(m)

        if skeleton in drug_skeletons:
            # This lead makes no claim about what was or was not measured -- the
            # family is what distinguishes the verdict, and `phrase` right after the
            # dash says what happened. A lead that cannot contradict the evidence
            # beside it is better than one kept in step with it by hand.
            return {"verdict": "PRECURSOR TO A KNOWN DRUG",
                    "headline": f"In the skeleton family of an approved drug {DASH} {phrase}; "
                                f"family {skeleton} contains {drug_skeletons[skeleton]}.",
                    "because": [nothing,
                                f"another COCONUT entry in skeleton family {skeleton} is an "
                                f"approved drug: {drug_skeletons[skeleton]}"],
                    "caveats": ["shared skeleton is not a synthetic or biosynthetic route; "
                                "it only says the two are the same structure family"]}

        # `drug_like` is the three stored criteria and nothing else, computed once
        # above this table. A PAINS match here means NOT DRUG-LIKE, never an
        # artifact: nothing looked active.
        return {"verdict": ("NO POTENCY MEASURED, DRUG-LIKE" if drug_like
                            else "NO POTENCY MEASURED, NOT DRUG-LIKE"),
                "no_potency_reason": no_potency_reason(m),
                # The verdict is split by drug-likeness; the sentence a reader sees
                # first has to say which kind of nothing it is, and its caveat comes
                # from the same lookup so the two agree.
                "headline": f"{lead} {DASH} {phrase}.",
                "because": [nothing] + _drug_likeness_because(d, drug_like),
                "caveats": [no_data_caveat]}

    # The single exit. The shared caveats, then the family mark unless this
    # verdict is exempt, then the caveats this verdict added for itself. The
    # mark's position is the one it has always had on the four branches that
    # remembered it, so the two it was missing from gain a caveat and no row's
    # existing caveats are reordered.
    #
    # Review N1, and this wave introduced it: moving the outage return INTO
    # `chosen()` put it below the shared-caveat block for the first time, so a
    # step-3c outage on a connectivity-class match shipped the stereochemistry
    # caveat on a NO VERDICT row -- a sentence that says "the evidence below is
    # the range across all of them" about a row with no evidence. The third
    # return in `measured_activity` sets an outage state and leaves `match`
    # alone, which is why `ch["match"]` is still "connectivity class" there.
    #
    # So the shared caveats are dropped WHOLESALE on an outage rather than
    # gated one by one, for the same reason the mark is applied here rather than
    # per branch: every one of them qualifies evidence, an outage has none, and a
    # shared caveat added later must not have to remember this. Gated on the
    # same predicate the branch itself tests, so the two cannot disagree.
    out = chosen()
    mark = [] if out["verdict"] in MARK_EXEMPT_VERDICTS else not_a_new_lead
    shared = [] if present.is_outage(m["state"]) else caveats
    return {**out, "caveats": shared + mark + out["caveats"]}


# ----------------------------------------------------------------- the result
# One small JSON file per plant, committed to the repository, so a fresh clone
# shows real output having fetched nothing. It holds conclusions and the
# identifiers behind them -- never the raw API responses, which live in
# .cache/ and are deliberately NOT committed.
RESULTS_DIR = ROOT / "data" / "results"
# What each version added, so a file's version says what a reader can expect of
# it and `load_result` has something to refuse against:
# 2: every verdict carries a `headline`, and every activity dict ChEMBL answered
# for carries the `aggregates` the verdict was computed from.
# 3: `NOTHING MEASURED` is gone, split into `NO POTENCY MEASURED, DRUG-LIKE` and
# `NO POTENCY MEASURED, NOT DRUG-LIKE`; every row carrying one of those two also
# carries `no_potency_reason`, which says which of the four kinds of nothing it
# is. Every activity citation -- in `best`, in `ranked` and in
# `aggregates.best_quantified` -- carries `assay_chembl_id` and
# `document_chembl_id`, so a number reaches the experiment and the paper behind
# it. The run record carries `targets_unanswered`: a ChEMBL target batch that
# did not answer is disclosed, not swallowed.
SCHEMA = "pharmakon/result/3"
DEFAULT_PLANT = "Papaver somniferum"


class SchemaMismatch(Exception):
    """A result file this build cannot read.

    Raised instead of rendering it. Every earlier version is missing something
    this build reads: a schema-1 file has no `headline` and no `aggregates`, and
    a schema-2 file has no `no_potency_reason` on its no-potency rows and no
    assay or document id on its citations. Rendering either against schema-3
    expectations would print blanks where a number, a reason or a link to the
    paper belongs -- and a page that shows a blank where a count belongs is worse
    than one that refuses to load. The verdict strings moved too, so a schema-2
    file would also show `NOTHING MEASURED`, a label this build no longer has a
    gloss for.
    """


def load_result(path: Path) -> dict:
    """Read a committed result file, refusing any schema but this build's."""
    data = json.loads(path.read_text(encoding="utf-8"))
    found = data.get("schema")
    if found != SCHEMA:
        raise SchemaMismatch(
            f"{path.name}: schema is {found!r}, but this build reads {SCHEMA!r} only. "
            f"Re-run with --refresh to regenerate it.")
    return data


def slug(name: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")


# What to call a compound is a display choice, so it is present.py's; it is used
# here too, to name the examples a result file keeps for each drop reason.
label = present.label


def _compound_record(c: dict) -> dict:
    """What is kept for one compound. Small, and every claim traceable."""
    out = {
        "identifier": c["identifier"],
        "skeleton": c["identifier"].split(".")[0],
        "name": c.get("name"),
        "iupac_name": c.get("iupac_name"),
        "inchi_key": c["standard_inchi_key"],
        "smiles": c.get("canonical_smiles"),
        "organism_count": c.get("organism_count"),
    }
    for key in ("dropped", "drug_likeness", "verdict"):
        if key in c:
            out[key] = c[key]
    if c.get("chembl"):
        out["chembl"] = {k: c["chembl"].get(k)
                         for k in ("match", "evidence_level", "forms_in_chembl")}
    if "activity" in c:
        out["activity"] = c["activity"]
    return out


def build_result(query: str, s1: dict, s2: dict, compounds: list[dict], survivors: list[dict],
                 targets: dict, s4: dict, drug_skeletons: dict,
                 targets_unanswered: list[str],
                 resolved_names: dict[str, str] | None = None) -> dict:
    """Everything the renderer needs, and nothing that would bloat the repo."""
    referenced = {acc for c in survivors for b in c["activity"].get("best", [])
                  for acc in b.get("uniprot", [])}
    dropped: dict[str, dict] = {}
    for c in compounds:
        if "dropped" not in c:
            continue
        reason = c["dropped"].split(":")[0] + ":" + (
            c["dropped"].split(":")[1].split(" reported")[0] if c["dropped"].startswith("class")
            else f" reported in >= {UBIQUITOUS_ORGANISM_COUNT} organisms"
            if c["dropped"].startswith("ubiq") else c["dropped"].split(":", 1)[-1])
        bucket = dropped.setdefault(reason, {"n": 0, "examples": []})
        bucket["n"] += 1
        if len(bucket["examples"]) < 5:
            bucket["examples"].append(label(c))
    counts = [c.get("organism_count") or 0 for c in compounds]
    buckets = Counter("1" if n <= 1 else "2-9" if n < 10 else "10-49" if n < 50 else
                      "50-99" if n < 100 else "100-499" if n < 500 else "500+" for n in counts)
    calls: dict[str, dict] = {}
    for call in CALLS:
        k = f"{call['step']} {call['database']}"
        e = calls.setdefault(k, {"step": call["step"], "database": call["database"],
                                 "calls": 0, "succeeded": 0, "live": 0, "skipped": 0})
        e["calls"] += 1
        e["succeeded"] += call.get("status") == 200
        e["live"] += call["source"] == "live"
        e["skipped"] += call["source"] == "skipped"
    return {
        "schema": SCHEMA,
        "query": query,
        "retrieved": time.strftime("%Y-%m-%d"),
        "step1_gbif": s1,
        "step2_coconut": {k: v for k, v in s2.items() if k != "compounds"}
        | {"distinct": len(compounds),
           "skeletons": len({c["identifier"].split(".")[0] for c in compounds})},
        "filter": {"dropped_by_reason": dropped, "survivors": len(survivors),
                   "organism_count_buckets": {b: buckets[b] for b in
                                              ["1", "2-9", "10-49", "50-99", "100-499", "500+"]},
                   "ubiquitous_threshold": UBIQUITOUS_ORGANISM_COUNT},
        "step3_chembl": {
            "match": dict(Counter(c["chembl"]["match"] for c in survivors)),
            "forms": sum(len(c["chembl"]["forms"]) for c in survivors),
            "activity_state": dict(Counter(c["activity"]["state"] for c in survivors)),
            "targets_seen": len(targets),
            "targets_unanswered": len(targets_unanswered),
            "targets_by_type": dict(Counter(t["target_type"]
                                            for t in targets.values()).most_common()),
        },
        "step4_uniprot": {
            "asked_about": s4["asked_about"], "returned": len(s4["proteins"]),
            # Kept apart from the shortfall, so the page can say which it is: an
            # accession UniProt did not answer for is not an obsolete accession.
            "unanswered": len(s4.get("unanswered") or []),
            "reviewed": sum(1 for p in s4["proteins"].values() if p["reviewed"]),
            "with_function": sum(1 for p in s4["proteins"].values() if p["function"]),
            "with_reactome": sum(1 for p in s4["proteins"].values() if p["reactome"]),
            "organisms": dict(Counter(p["organism"] or "(organism not stated)"
                                      for p in s4["proteins"].values()).most_common(8)),
        },
        "drug_skeletons": drug_skeletons,
        # Compound name -> InChIKey, as PubChem answered at build time. Kept so
        # that --show works on a fresh clone without a single call: COCONUT's own
        # names are registry numbers, so a name can only be matched by structure.
        "resolved_names": resolved_names or {},
        "verdict_tally": dict(Counter(c["verdict"]["verdict"] for c in survivors).most_common()),
        # Only the proteins actually cited by a record in `best` (the top ten
        # targets), with the function text clipped: this file is a result, not a
        # copy of UniProt.
        "proteins": {acc: dict(p, function=(p["function"] or "")[:300] or None)
                     for acc, p in s4["proteins"].items() if acc in referenced},
        "compounds": [_compound_record(c) for c in compounds],
        "calls": sorted(calls.values(), key=lambda e: (e["step"], e["database"])),
    }


# ---------------------------------------------------------------------- print
# Not one sentence below is written here, and not one value below is formatted
# here either. Every string a reader sees is built in present.py, which the page
# calls for the same strings; what stays here is terminal layout -- column
# widths, the 24-character name column, the 90-character example clip,
# indentation.
#
# The line between the two is: padding and clipping a string to a column is
# layout; deciding how a number is written, or which word stands for a value, is
# a claim. row() used to do the second -- "QED 0.70" and "PAINS YES" where the
# page said "0.7" and "none" -- so the terminal and the page described one
# compound in two independently composed ways. Both were true. That is exactly
# the drift that cannot be allowed to be possible, so the cells come from
# present.drug_likeness_cells now and only their widths are decided here.
# Alignment is layout too: numbers to the right so their digits line up, the
# PAINS substructure to the left because it is a name. 18 is the longest name
# in this data ("anil_di_alk_C(246)"); a longer one widens its row rather than
# being cut, because what matched is the whole point of printing it.
DRUG_LIKENESS_WIDTHS = {"qed": ">4", "mw": ">6", "logp": ">5", "lipinski_violations": ">1",
                        "pains_text": "<18"}
# What those cells occupy once their headings and the two-space gaps are counted,
# so the header rule above the table is padded to the same width by arithmetic
# rather than by a number somebody kept in step by hand.
DRUG_LIKENESS_WIDTH = (
    sum(len(heading) + 1 + int(DRUG_LIKENESS_WIDTHS[key][1:])
        for key, heading, _write in present.DRUG_LIKENESS_COLUMNS)
    + 2 * (len(present.DRUG_LIKENESS_COLUMNS) - 1))


def row(v: dict) -> str:
    """One line of the side-by-side table, from one present.compound_view.

    The name is clipped to its column HERE and nowhere else: the view keeps it
    whole, because the page shows the same string and a clipped name is data
    loss. The two columns are padded apart and never summed.
    """
    a = v["activity"]
    left = "  ".join(f"{c['heading']} {c['text']:{DRUG_LIKENESS_WIDTHS.get(c['key'], '')}}"
                     for c in v["drug_likeness"]["cells"])
    return (f"{v['label'][:24]:<24} {v['identifier']:<14} | {left} | "
            f"phase {v['phase']:<4}| {a['evidence_level']:<8}| "
            f"{present.activity_summary(a, width=3)}")


def detail(c: dict, proteins: dict[str, dict] | None = None) -> None:
    v = present.compound_view(c, proteins or {})
    a, vd = v["activity"], v["verdict"]
    print(f"\n  {v['label']}   {v['identifier']}   {v['organisms']}")
    print(f"    COCONUT   {c['inchi_key']}  {v['coconut_url']}")
    if "dropped" in v:
        print(f"    {v['dropped']}")
    if vd:
        print(f"    VERDICT   {vd['verdict']}  -- {vd['gloss']}")
        # --show is what somebody runs who cares about one compound, which makes
        # it the worst place of all to leave the verdict unexplained.
        print(f"      {vd['headline']}")
        for b in vd["because"]:
            print(f"      because   {b}")
        # Beside the verdict, in the same block, before any evidence: a caveat
        # qualifies the verdict and is not something to find further down. The
        # same exception as the table: not the one the headline above states.
        for b in vd["caveats_beside"]:
            print(f"      caveat    {b}")
    print(f"    {present.DRUG_LIKENESS_HEADING}")
    # Every number RDKit computed, written the way the page writes it. This was
    # a second hand-composed dump -- "QED 0.7 ... Lipinski violations 0" -- and
    # it disagreed with both the table above it and the page.
    print("      " + "  ".join(f"{c['heading']} {c['text']}"
                               for c in v["drug_likeness"]["all_cells"]))
    print(f"    {present.ACTIVITY_HEADING}")
    if not a["match_line"]:
        print(f"      {a['state']}")
        return
    print(f"      {a['match_line']}")
    # One line per ChEMBL form, from the view: the widths and the 28-character
    # name column are this terminal's, every value AND every label in them is
    # present's. It used to print ChEMBL's unset fields as str(None) --
    # "max_phase=None", which reads as a value where it means "ChEMBL records no
    # phase for this form". They read "-" now, as they already did in the view.
    # "form" and "max_phase=" were this file's own words for what the page calls
    # "ChEMBL id" and "max phase": the same two surfaces problem as the table.
    for f in a["forms"]:
        cells = {c["key"]: c for c in f["cells"]}
        name, phase = cells["pref_name"], cells["max_phase"]
        print(f"        {present.PAGE['form_id']} {f['chembl_id']:<16} "
              f"{name['heading']} {name['text'][:28]:<28} "
              f"{phase['heading']} {phase['text']:<5} {f['counts_line']}  {f['url']}")
    if not a["measured"]:
        print(f"      {a['state']}")
    if a["records_line"]:
        print(f"      {a['records_line']}")
        if a["class_range"]:
            print(f"      {a['class_range']}")
        print(f"      {a['tested_line']}")
        # The ten records below are the ten strongest, one per protein, out of as
        # many as 584. Ten lines printed under nothing read as all of them, and a
        # reader of the terminal had no way to know nine were left out: this is
        # the same defect as the hand-composed "QED 0.70", one surface saying less
        # about the same evidence than the other. The page's own sentence, in the
        # page's own words -- not a second wording of it.
        if a["records_shown_line"]:
            print(f"      {a['records_shown_line']}")
        for r in a["records"]:
            # "via form" was this file's wording of the page's "via ChEMBL
            # form", which is formatting and not a value: same class as the
            # drug-likeness cells, so the words come from present.
            print(f"        pChEMBL {r['pchembl']:<5} {r['type']:<7} {r['target']} "
                  f"[{r['organism']}] {r['target_chembl_id']}  "
                  f"{present.PAGE['record_form']} {r['form']}")
            for p in r["proteins"]:
                print(f"          {p['line']}")
                if p["function"]:
                    print(f"            {present.function_line(p['function'], 150)}")
        print(f"      {a['excluded_line']}")


def render(result: dict, show: str = "", top: int = 20, live: bool = False) -> None:
    """Print a result. Identical whether it was just fetched or read from disk.

    Every string printed comes from present.plant_view, so the page shows the
    same sentences; the widths, the indentation and the clips are this
    function's, and they stop at the edge of a string.
    """
    view = present.plant_view(result, live=live)
    compounds, proteins = result["compounds"], result["proteins"]
    cols = view["table"]["columns"]

    print(f"QUERY  {view['header']['query']!r}")
    print(f"       {view['header']['provenance']}\n")

    for step in view["steps"]:
        print(step["title"])
        for line in step["lines"]:
            print(f"        {line}")
        if step is view["filtered"]:
            # Counts in columns, and the examples clipped to the line: both are
            # this terminal's, which is why the view keeps the examples whole.
            for b in step["dropped"]:
                print(f"        {b['n']:>4}  {b['reason']:<62} e.g. {b['examples'][:90]}")
            print(f"        {step['survivors']['n']:>4}  {step['survivors']['text']}")
            print(f"        {step['buckets_line']}")
        print()

    print(view["table"]["title"])
    print(f"{cols['compound']:<24} {cols['identifier']:<14} | "
          f"{cols['drug_likeness']:<{DRUG_LIKENESS_WIDTH}} | "
          f"{cols['chembl']:<10}| {cols['evidence']:<8}| {cols['activity']}")
    for v in view["rows"]:
        print(row(v))
        # The verdict in one sentence, under every row and not only the top 20.
        # The columns above it are numbers; this is the line that says what they
        # amount to, and it is the only place in the table a reader is told that
        # a phase came from the connectivity class, that a count is an absence of
        # data rather than of activity, or that a database did not answer.
        print(f"      {v['verdict']['headline']}")
        # And its caveats, here rather than only in the top-20 block below: a
        # caveat qualifies the verdict, so it goes wherever the verdict goes. The
        # one a NOTHING MEASURED headline already states is left out by
        # present.caveats_beside, which drops it per caveat and never per row.
        for b in v["verdict"]["caveats_beside"]:
            print(f"      caveat: {b}")
    print(f"  ({view['sort_note']})")
    print(f"  ({view['phase_note']})")

    print(f"\n{present.verdicts_title(top)}")
    for line in view["verdicts"]["preamble"]:
        print(f"  {line}")
    print(f"\n{'#':>3}  {cols['compound']:<24} {cols['identifier']:<14} "
          f"{cols['evidence']:<9} {cols['verdict']}")
    for i, v in enumerate(view["rows"][:top], 1):
        vd = v["verdict"]
        print(f"{i:>3}  {v['label'][:24]:<24} {v['identifier']:<14} "
              f"{v['activity']['evidence_level']:<9} {vd['verdict']}")
        print(f"     why: {vd['because'][0]}")
        for b in vd["because"][1:]:
            print(f"          {b}")
        for b in vd["caveats"]:
            print(f"     caveat: {b}")
    print(f"\n  {view['verdicts']['tally_line']}")

    wanted = [w.strip().lower() for w in show.split(",") if w.strip()]
    if wanted:
        print(f"\n{present.SHOW_TITLE}")
        position = {v["identifier"]: i for i, v in enumerate(view["rows"], 1)}
        known = result.get("resolved_names") or {}
        for w in wanted:
            # Names resolved when the result was built need no call. A name that
            # was not asked for then needs one PubChem lookup, and says so.
            key = known.get(w)
            if key is None:
                if not live:
                    print(f"\n   ({present.pubchem_lookup_note(w)})")
                key = resolve_name(w)
            if key is None:
                print(f"\n== {w.upper()}: {present.UNRESOLVED_NAME}")
                continue
            hits = [c for c in compounds if c["inchi_key"][:14] == key[:14]]
            exact = [c for c in hits if c["inchi_key"] == key]
            print(f"\n== {w.upper()}  (PubChem: {key})")
            for line in present.lookup_lines(len(hits), len(exact)):
                print(f"   {line}")
            for c in hits:
                if "drug_likeness" not in c:
                    continue
                detail(c, proteins)
                if c["identifier"] in position:
                    print(f"    {present.listed_at(position[c['identifier']], len(view['rows']))}")

    print(f"\n{view['ledger']['title']}")
    if view["ledger"]["note"]:
        print(f"  {view['ledger']['note']}")
    for e in view["ledger"]["entries"]:
        print(f"  step {e['step']:<3} {e['database']:<8} {e['text']}")


# ----------------------------------------------------------------------- live
def run_chain(name: str, show_names: list[str] | None = None) -> dict:
    """Steps 1-4 against the live databases, then the verdicts. Cached on disk."""
    s1 = step1_gbif(name)
    if not s1["ok"] or s1["match_type"] == "NONE":
        raise SystemExit(f"GBIF has no usable match for {name!r}: {s1}")
    taxon = s1["accepted_name"] or name
    _progress(f"  step 1 ok: {s1['matched_name']} ({s1['status']})")

    s2 = step2_coconut(taxon)
    compounds = s2["compounds"]
    _progress(f"  step 2 ok: {len(compounds)} of {s2['total']} rows")

    for c in compounds:
        mol = Chem.MolFromSmiles(c.get("canonical_smiles") or "")
        if mol is None:
            c["dropped"] = "structure could not be parsed"
            continue
        reason = primary_metabolite_reason(mol, c.get("organism_count"))
        if reason:
            c["dropped"] = reason
        c["drug_likeness"] = drug_likeness(mol)
    survivors = [c for c in compounds if "dropped" not in c]
    _progress(f"  filter + RDKit ok: {len(survivors)} survivors")

    step3_molecules(survivors)
    step3_activities(survivors)
    targets, targets_unanswered = step3_targets(survivors)
    for c in survivors:
        c["activity"] = measured_activity(c["chembl"], targets)
    s4 = step4_uniprot(targets)

    drug_skeletons = {}
    for c in survivors:
        phase = c["activity"].get("max_phase")
        if c["chembl"]["match"] == "exact" and phase is not None and float(phase) >= 4:
            drug_skeletons.setdefault(c["identifier"].split(".")[0],
                                      f"{label(c)} ({c['activity']['forms'][0]['chembl_id']})")
    for c in survivors:
        c["verdict"] = verdict(c, drug_skeletons)

    resolved = {}
    for w in show_names or []:
        key = resolve_name(w)
        if key:
            resolved[w] = key
    return build_result(name, s1, s2, compounds, survivors, targets, s4, drug_skeletons,
                        targets_unanswered, resolved)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(
        description="Pharmakon: ask several public databases about one plant's compounds.")
    parser.add_argument("name", nargs="?", default=DEFAULT_PLANT,
                        help=f"plant name (default: {DEFAULT_PLANT}, which ships with a result)")
    parser.add_argument("--show", default="", help="comma-separated compound names to detail")
    parser.add_argument("--top", type=int, default=20, help="how many rows to assign verdicts to")
    parser.add_argument("--refresh", action="store_true",
                        help="ignore the committed result and fetch live")
    parser.add_argument("--list", action="store_true", help="list the committed results and exit")
    args = parser.parse_args()

    if args.list:
        for path in sorted(RESULTS_DIR.glob("*.json")):
            try:
                r = load_result(path)
            except SchemaMismatch as e:
                # Listing a file that cannot be rendered, without saying so, would
                # be the quiet failure the guard exists to prevent.
                print(f"  {present.UNREADABLE_LABEL:<30}      {e}")
                continue
            # The sentence the index page lists this same file with. This line
            # composed its own -- "{n} survivors   retrieved {date}", which read
            # "1 survivors" for a plant with one survivor -- so --list and the
            # page said the same thing in two wordings, one of which was wrong.
            print(f"  {r['query']:<30} {present.result_entry(r)['text']}   "
                  f"{path.relative_to(ROOT)}")
        return

    path = RESULTS_DIR / f"{slug(args.name)}.json"
    if path.exists() and not args.refresh:
        try:
            result = load_result(path)
        except SchemaMismatch as e:
            # One line, not a traceback: this is a stale file, not a crash. The
            # exception still reaches any caller that imports load_result.
            raise SystemExit(str(e))
        render(result, show=args.show, top=args.top, live=False)
        return

    _progress(f"no committed result for {args.name!r}; fetching live. The first run for a plant "
              f"makes a few hundred calls and takes minutes; everything is cached under .cache/, "
              f"so later runs are fast.")
    result = run_chain(args.name, [w.strip().lower() for w in args.show.split(",") if w.strip()])
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    _progress(f"wrote {path.relative_to(ROOT)} "
              f"({path.stat().st_size / 1024:.0f} KB) -- commit this, never .cache/")
    render(result, show=args.show, top=args.top, live=True)


if __name__ == "__main__":
    main()
