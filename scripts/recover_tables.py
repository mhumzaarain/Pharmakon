"""Recover the result tables from the old notebook's saved output cells.

The Neo4j graph behind plantgraph/notebooks/Results/Final_Results.ipynb is gone.
What survives is whatever pandas rendered into the notebook. This script copies
those rendered tables out to data/recovered/*.csv, verbatim, and writes a
manifest recording how much of each table pandas actually showed.

Nothing is repaired here. Truncated cells stay truncated ("..."), and rows that
pandas elided are simply absent. Repair and bookkeeping belong to normalise.py.

Usage:  python scripts/recover_tables.py [path/to/Final_Results.ipynb]
"""

from __future__ import annotations

import ast
import csv
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NOTEBOOK = ROOT / "plantgraph" / "notebooks" / "Results" / "Final_Results.ipynb"
OUT_DIR = ROOT / "data" / "recovered"

# Notebook cell index -> table name. Cell indices are stable because the old
# repository is frozen; if a cell is missing the script fails loudly.
TABLES = {
    7: "01_mediterranean_plant_locations",
    10: "02_count_wound_plants_and_diseases",
    13: "03_wound_plants_by_property_count",
    16: "04_count_plants_and_compounds",
    19: "05_top_compounds_by_qed",
    22: "06_plant_evidence_compound",
    25: "07_chemical_classes",
    28: "08_combined_score_candidates",
    31: "09_approved_drug_matches",
    34: "10_count_approved_drug_matches",
    37: "11_plants_by_approved_drug_matches",
    40: "12_lipinski_filter",
    43: "13_np_classifier_pathways",
    46: "14_compounds_shared_across_plants",
    49: "15_genus_productivity",
    52: "16_ec_codes",
    54: "17_novel_candidates_not_approved",
}


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._cell = ""

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(self._cell.strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell += data


def _html_table(cell: dict) -> str:
    for out in cell.get("outputs", []):
        html = out.get("data", {}).get("text/html")
        if html:
            return "".join(html)
    raise SystemExit("expected a rendered table in this cell and found none")


def _query_parameters(cell: dict) -> dict:
    """The old queries' two filters, read as literals (the cell is never run)."""
    values: dict[str, list[str]] = {}
    for node in ast.parse("".join(cell["source"])).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:  # e.g. areas = areas_west + areas_central + ...
                pass
    areas = {k: v for k, v in values.items() if k.startswith("areas_")}
    return {"areas_by_subregion": areas, "filtered_words": values["filtered_words"]}


def main() -> None:
    notebook = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_NOTEBOOK
    cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = []

    for idx, name in TABLES.items():
        html = _html_table(cells[idx])
        parser = _TableParser()
        parser.feed(html)
        header = parser.rows[0][1:]  # drop the pandas index column
        body = [r[1:] for r in parser.rows[1:]]
        elided = any(r and all(c == "..." for c in r) for r in body)
        body = [r for r in body if not all(c == "..." for c in r)]

        claimed = re.search(r"(\d+) rows × (\d+) columns", html)
        rows_in_query = int(claimed.group(1)) if claimed else len(body)
        truncated = {
            col: n
            for j, col in enumerate(header)
            if (n := sum(1 for r in body if r[j].endswith("...")))
        }

        with (OUT_DIR / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(header)
            writer.writerows(body)

        manifest.append(
            {
                "table": name,
                "notebook_cell": idx,
                "columns": header,
                "rows_recovered": len(body),
                "rows_in_original_query": rows_in_query,
                "rows_elided_by_pandas": elided,
                "cells_truncated_by_pandas": truncated,
            }
        )
        print(f"{name:42s} {len(body):>4} of {rows_in_query:>6} rows  truncated={truncated}")

    (OUT_DIR / "query_parameters.json").write_text(
        json.dumps(_query_parameters(cells[4]), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (OUT_DIR / "manifest.json").write_text(
        json.dumps({"source_notebook": str(notebook.relative_to(ROOT)).replace("\\", "/"),
                    "tables": manifest}, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
