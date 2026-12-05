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
