"""Builders, so a test states only what it varies. Later tasks append to this file."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# server/ has no __init__.py; with the repo root on sys.path it imports as a
# namespace package, so `from server.chain import verdict` works.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def poppy():
    return json.loads((ROOT / "data/results/papaver-somniferum.json").read_text("utf-8"))


@pytest.fixture
def activity():
    def make(**over):
        base = {"state": "measured", "evidence_level": "compound", "records_all": 10,
                "records_single_protein": 10, "proteins_tested": 3,
                "proteins_with_potency": 2, "proteins_at_1uM_or_better": 1,
                "screening_only": False, "top_is_screening": False, "max_phase": None,
                "best": [{"pchembl": 8.0, "type": "Ki", "target": "Mu-opioid",
                          "organism": "Homo sapiens", "target_chembl_id": "CHEMBL233",
                          "uniprot": ["P35372"], "form": "CHEMBL70"}],
                "forms": [], "excluded_target_types": {}}
        return {**base, **over}
    return make


@pytest.fixture
def compound(activity):
    def make(identifier="CNP0000001.0", pains=(), qed=0.7, viol=0, match="exact", **act):
        return {"identifier": identifier,
                "drug_likeness": {"qed": qed, "pains": list(pains),
                                  "lipinski_violations": viol},
                "chembl": {"match": match, "evidence_level":
                           "compound" if match == "exact" else "skeleton",
                           "forms_in_chembl": None if match == "exact" else 6},
                "activity": activity(**act)}
    return make


@pytest.fixture
def targets():
    """Target lookup in step3_targets' shape. A spec value is a type string or a
    (type, organism) tuple; organism defaults to Homo sapiens."""
    def make(spec):
        out = {}
        for tid, v in spec.items():
            ttype, organism = (v, "Homo sapiens") if isinstance(v, str) else v
            out[tid] = {"target_chembl_id": tid, "target_type": ttype,
                        "pref_name": f"name of {tid}", "organism": organism,
                        "target_components": [{"accession": f"ACC_{tid}"}]}
        return out
    return make


@pytest.fixture
def act():
    """One activity record. pchembl may be None (no potency value)."""
    def make(target_id, pchembl, standard_type):
        return {"target_chembl_id": target_id, "standard_type": standard_type,
                "pchembl_value": None if pchembl is None else str(pchembl)}
    return make


@pytest.fixture
def form():
    """One ChEMBL entry. max_phase is passed through exactly as given."""
    def make(chembl_id, activities, complete=True, max_phase=None):
        return {"molecule": {"molecule_chembl_id": chembl_id, "pref_name": chembl_id.title(),
                             "max_phase": max_phase, "first_approval": None,
                             "molecule_structures": {"standard_inchi_key": f"KEY-{chembl_id}"}},
                "activities": activities, "complete": complete}
    return make
