"""The README cannot state a verdict count that the committed data contradicts.

A count in the README is a claim about the data. Task 12 regenerated poppy and the
README table kept the old 25 / 20 for a whole task, because nothing tied the two.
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
