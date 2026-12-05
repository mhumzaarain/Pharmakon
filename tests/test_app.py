"""The schema guard on committed result files. The rest of this file arrives in Task 9."""
import json

import pytest

from server.chain import SCHEMA, SchemaMismatch, load_result


def test_the_schema_constant_is_version_two():
    assert SCHEMA == "pharmakon/result/2"


def test_a_schema_1_file_is_refused_not_half_rendered(tmp_path):
    """Poppy's committed file is schema 1 today. Rendering it against schema-2
    expectations would show blanks where numbers belong."""
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"schema": "pharmakon/result/1", "compounds": []}), "utf-8")
    with pytest.raises(SchemaMismatch, match="pharmakon/result/1"):
        load_result(p)


def test_a_file_with_no_schema_at_all_is_refused(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"compounds": []}), "utf-8")
    with pytest.raises(SchemaMismatch):
        load_result(p)


def test_a_schema_2_file_loads_unchanged(tmp_path):
    """The guard must not be a wall: a current file comes back exactly as written."""
    body = {"schema": SCHEMA, "query": "Papaver somniferum", "compounds": []}
    p = tmp_path / "x.json"
    p.write_text(json.dumps(body), "utf-8")
    assert load_result(p) == body


def test_the_message_names_both_schemas_so_the_fix_is_obvious(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"schema": "pharmakon/result/1"}), "utf-8")
    with pytest.raises(SchemaMismatch) as e:
        load_result(p)
    assert "pharmakon/result/1" in str(e.value) and SCHEMA in str(e.value)
    assert "--refresh" in str(e.value)
