"""Normalise the 17 recovered result tables into four relational tables.

    data/recovered/*.csv  ->  data/normalised/{plants,compounds,plant_compound,uses}.csv

The four tables stay separate on purpose. A plant with 5 compounds and 5 uses is
5 + 5 rows here; flattened it would be 25 rows and every count would lie.

Rules this script follows:
  * Nothing is invented. A value that was not recovered is left blank.
  * Every row says which recovered table(s) it came from.
  * Text that pandas cut off at display width keeps its "..." and is flagged.
  * Two tables disagreeing about the same fact is reported, never averaged away.

Usage:  python scripts/normalise.py
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN_DIR = ROOT / "data" / "recovered"
OUT_DIR = ROOT / "data" / "normalised"

# Column names drifted between the old queries. Map them onto one vocabulary.
ALIASES = {
    "qed_score": "qed",
    "drug_likeness_qed": "qed",
    "np_likeness": "np_score",
    "sample_properties": "evidence",
    "wound_healing_evidence": "evidence",
    "wound_evidence": "evidence",
    "therapeutic_properties": "evidence",
}
COMPOUND_NUMERIC = ["mol_weight_da", "alogp", "hbd", "hba", "tpsa", "qed", "np_score"]

# Tables whose query required zero Lipinski violations (and TPSA <= 140).
LIPINSKI_TABLES = {"12", "17"}
# Table 17's query additionally required NO DrugCentral match in the old graph.
NO_DRUG_MATCH_TABLE = "17"
DRUG_MATCH_TABLE = "09"
# Table 03 collected every matching use string; all others kept only the first 3.
FULL_USE_LIST_TABLE = "03"
# Keywords of 3 letters or fewer matched inside unrelated words in the old
# substring filter ("ROS" hits "prostatitis", "leprosy", "arteriosclerosis").
SHORT_KEYWORD_MAX = 4


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def is_truncated(text: str) -> bool:
    return text.endswith("...")


def load_tables() -> dict[str, list[dict[str, str]]]:
    tables = {}
    for path in sorted(IN_DIR.glob("[0-9][0-9]_*.csv")):
        with path.open(encoding="utf-8", newline="") as fh:
            rows = [
                {ALIASES.get(k, k): v for k, v in row.items()} for row in csv.DictReader(fh)
            ]
        tables[path.name[:2]] = rows
    return tables


class Conflicts:
    """Collects disagreements between tables so they are reported, not hidden."""

    def __init__(self) -> None:
        self.items: list[str] = []

    def merge(self, record: dict, field: str, value: str, what: str, table: str) -> None:
        if value == "":
            return
        old = record.get(field, "")
        if old == "":
            record[field] = value
        elif old != value:
            try:
                same = float(old) == float(value)
            except ValueError:
                same = False
            if not same:
                self.items.append(f"{what}: {field} = {old!r} vs {value!r} (table {table})")


def main() -> None:
    tables = load_tables()
    params = json.loads((IN_DIR / "query_parameters.json").read_text(encoding="utf-8"))
    keywords = params["filtered_words"]
    conflicts = Conflicts()

    # ------------------------------------------------------------------ compounds
    # A compound is identified by (name as recovered, qed, np_score): the three
    # fields present in every compound-bearing table. Name alone is not enough
    # for truncated names, which can share their first 46 characters.
    raw: dict[tuple, dict] = {}

    def compound(row: dict, table: str) -> dict:
        key = (row["compound_name"], row["qed"], row["np_score"])
        rec = raw.setdefault(key, {"name": row["compound_name"], "tables": set()})
        rec["tables"].add(table)
        for f in COMPOUND_NUMERIC:
            conflicts.merge(rec, f, row.get(f, ""), f"compound {row['compound_name']!r}", table)
        return rec

    links: dict[tuple, dict] = {}  # (compound key, plant) -> link
    # Each old query returned one row per compound (table 14) or per
    # plant+compound(+EC code). Seeing the same row twice in one table therefore
    # means two different compounds that this key cannot tell apart: in practice
    # stereoisomers whose names were cut off before the part that differs.
    seen_rows: dict[tuple, int] = defaultdict(int)
    hidden: dict[tuple, int] = defaultdict(lambda: 1)
    ec_codes: dict[tuple, set] = defaultdict(set)

    for table, rows in tables.items():
        for row in rows:
            if "compound_name" not in row:
                continue
            rec = compound(row, table)
            key = (rec["name"], rec["qed"], rec["np_score"])
            row_id = (table, key, row.get("plant_name"), row.get("ec_code"))
            seen_rows[row_id] += 1
            hidden[key] = max(hidden[key], seen_rows[row_id])
            if "plant_name" in row:
                link = links.setdefault((key, row["plant_name"]), {"tables": set(), "basis": set()})
                link["tables"].add(table)
                link["basis"].add("row")
            if table == "14" and seen_rows[row_id] == 1:
                rec["plant_count_reported"] = row["plant_count"]
            if table == "14":
                cell = row["source_plants"].strip("[]")
                names = cell.split(", ")
                if is_truncated(row["source_plants"]):
                    names = names[:-1]  # the last name is cut off mid-word; drop it
                for plant in names:
                    link = links.setdefault((key, plant), {"tables": set(), "basis": set()})
                    link["tables"].add(table)
                    link["basis"].add("shared-plants list")
            if table == DRUG_MATCH_TABLE:
                conflicts.merge(rec, "approved_drug_name", row["approved_drug_name"],
                                rec["name"], table)
                conflicts.merge(rec, "drugcentral_id", row["drugcentral_id"], rec["name"], table)
            if "ec_code" in row:
                ec_codes[key].add(row["ec_code"])

    # Fold a truncated name into a complete one only when exactly one complete
    # name starts with it AND qed and np_score agree. Recorded, never silent.
    complete = [k for k in raw if not is_truncated(k[0])]
    merged_into: dict[tuple, tuple] = {}
    for key in raw:
        if not is_truncated(key[0]):
            continue
        stem = key[0][:-3]
        hits = [c for c in complete if c[0].startswith(stem) and c[1:] == key[1:]]
        if len(hits) == 1:
            merged_into[key] = hits[0]
    for src, dst in merged_into.items():
        a, b = raw[src], raw[dst]
        for f in [*COMPOUND_NUMERIC, "plant_count_reported", "approved_drug_name",
                  "drugcentral_id"]:
            conflicts.merge(b, f, a.get(f, ""), f"compound {b['name']!r} (prefix merge)", "merge")
        b["tables"] |= a["tables"]
        b.setdefault("aliases", set()).add(a["name"])
        ec_codes[dst] |= ec_codes.pop(src, set())
        hidden[dst] = max(hidden[dst], hidden[src])
        for (ckey, plant), link in list(links.items()):
            if ckey == src:
                target = links.setdefault((dst, plant), {"tables": set(), "basis": set()})
                target["tables"] |= link["tables"]
                target["basis"] |= link["basis"]
                del links[(ckey, plant)]
        del raw[src]

    ordered = sorted(raw, key=lambda k: (is_truncated(k[0]), k[0], k[1], k[2]))
    compound_id = {key: f"C{i:03d}" for i, key in enumerate(ordered, 1)}

    compounds_out = []
    for key in ordered:
        rec = raw[key]
        t = rec["tables"]
        if rec.get("approved_drug_name"):
            drug_status = "matched"
        elif NO_DRUG_MATCH_TABLE in t:
            drug_status = "no_match_in_old_graph"
        else:
            drug_status = "not_recovered"
        compounds_out.append(
            {
                "compound_id": compound_id[key],
                "compound_name": rec["name"],
                "name_status": "truncated" if is_truncated(rec["name"]) else "complete",
                "distinct_compounds_at_least": hidden[key],
                "truncated_aliases_merged": " | ".join(sorted(rec.get("aliases", []))),
                **{f: rec.get(f, "") for f in COMPOUND_NUMERIC},
                "lipinski_pass": "yes" if t & LIPINSKI_TABLES else "not_recovered",
                "drug_match_status": drug_status,
                "approved_drug_name": rec.get("approved_drug_name", ""),
                "drugcentral_id": rec.get("drugcentral_id", ""),
                "ec_codes": ";".join(sorted(ec_codes.get(key, []))),
                "plant_count_reported": rec.get("plant_count_reported", ""),
                "source_tables": ";".join(sorted(t)),
            }
        )

    # --------------------------------------------------------------------- plants
    plants: dict[str, dict] = {}

    def plant(name: str, table: str) -> dict:
        rec = plants.setdefault(name, {"tables": set()})
        rec["tables"].add(table)
        return rec

    for table, rows in tables.items():
        for row in rows:
            if "plant_name" not in row:
                continue
            rec = plant(row["plant_name"], table)
            if table == "01":
                rec["areas"] = row["countries"].strip("[]")
            if table == "03":
                rec["use_string_count"] = row["property_count"]
            if table == "11":
                rec["approved_drug_compounds"] = row["matched_compounds"]
                rec["approved_drugs"] = row["approved_drugs"]
    for (_key, name), link in links.items():
        plant(name, "14" if link["basis"] == {"shared-plants list"} else min(link["tables"]))

    linked_plants = {name for (_k, name) in links}
    plants_out = []
    for name in sorted(plants):
        rec = plants[name]
        only_location_sample = rec["tables"] == {"01"}
        plants_out.append(
            {
                "plant_id": slug(name),
                "plant_name": name,
                "genus": name.replace("× ", "").split(" ")[0],
                "in_wound_use_set": "no" if only_location_sample else "yes",
                "region_filter": "Mediterranean basin (32 WCVP areas)",
                "areas_recovered": rec.get("areas", ""),
                "areas_truncated": "yes" if is_truncated(rec.get("areas", "")) else "",
                "use_string_count": rec.get("use_string_count", ""),
                "approved_drug_compounds": rec.get("approved_drug_compounds", ""),
                "approved_drugs": rec.get("approved_drugs", ""),
                "compounds_recovered": sum(1 for (_k, n) in links if n == name),
                "source_tables": ";".join(sorted(rec["tables"])),
            }
        )

    # ------------------------------------------------------------- plant_compound
    plant_compound_out = sorted(
        (
            {
                "plant_id": slug(name),
                "compound_id": compound_id[key],
                "link_basis": ";".join(sorted(link["basis"])),
                "source_tables": ";".join(sorted(link["tables"])),
            }
            for (key, name), link in links.items()
        ),
        key=lambda r: (r["plant_id"], r["compound_id"]),
    )

    # ----------------------------------------------------------------------- uses
    # One row per distinct (plant, recovered use text). The text is a Cypher list
    # printed by pandas; its items contain commas themselves, so it cannot be
    # split back into individual use records without guessing. It is kept whole.
    uses: dict[tuple, dict] = {}
    for table, rows in tables.items():
        if table == "14":
            continue  # "shared" evidence pooled across plants; not attributable
        for row in rows:
            if "evidence" not in row or "plant_name" not in row:
                continue
            rec = uses.setdefault((row["plant_name"], row["evidence"]), {"tables": set()})
            rec["tables"].add(table)

    uses_out = []
    for (name, text), rec in sorted(uses.items()):
        visible = text.lower()
        hits = [k for k in keywords if k.lower() in visible]
        # A long keyword is one the old filter could plausibly have meant.
        strong = [k for k in hits if len(k) >= SHORT_KEYWORD_MAX]
        if strong:
            match_quality = "keyword visible"
        elif hits:
            match_quality = "short keyword inside another word only"
        else:
            match_quality = "no keyword visible in recovered text"
        uses_out.append(
            {
                "plant_id": slug(name),
                "use_text": text,
                "text_truncated": "yes" if is_truncated(text) else "",
                "list_scope": "all matching uses" if rec["tables"] == {FULL_USE_LIST_TABLE}
                else "first 3 matching uses only",
                "keywords_visible": ";".join(hits),
                "match_quality": match_quality,
                "source_tables": ";".join(sorted(rec["tables"])),
            }
        )

    # ---------------------------------------------------------------------- write
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, rows in [
        ("plants", plants_out),
        ("compounds", compounds_out),
        ("plant_compound", plant_compound_out),
        ("uses", uses_out),
    ]:
        with (OUT_DIR / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    # --------------------------------------------------------------------- report
    out = sys.stdout
    out.reconfigure(encoding="utf-8")

    def tally(rows, field):
        counts: dict[str, int] = defaultdict(int)
        for r in rows:
            counts[r[field]] += 1
        return dict(sorted(counts.items()))

    print(f"plants          {len(plants_out):>4}   "
          f"in_wound_use_set: {tally(plants_out, 'in_wound_use_set')}")
    print(f"compounds       {len(compounds_out):>4}   "
          f"name_status: {tally(compounds_out, 'name_status')}")
    print(f"                       drug_match_status: {tally(compounds_out, 'drug_match_status')}")
    print(f"                       lipinski_pass: {tally(compounds_out, 'lipinski_pass')}")
    print(f"plant_compound  {len(plant_compound_out):>4}   "
          f"link_basis: {tally(plant_compound_out, 'link_basis')}")
    print(f"uses            {len(uses_out):>4}   match_quality: {tally(uses_out, 'match_quality')}")
    collapsed = [c for c in compounds_out if c["distinct_compounds_at_least"] > 1]
    print(f"rows that provably hide more than one compound: {len(collapsed)} "
          f"(by name_status: {tally(collapsed, 'name_status')})")
    print(f"truncated names folded into a complete name: {len(merged_into)}")
    orphans = [p["plant_name"] for p in plants_out
               if p["in_wound_use_set"] == "yes" and p["plant_name"] not in linked_plants]
    print(f"wound-set plants with no recovered compound: {len(orphans)}")
    print(f"conflicts between tables: {len(conflicts.items)}")
    for item in conflicts.items:
        print("   ", item)


if __name__ == "__main__":
    main()
