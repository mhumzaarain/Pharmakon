"""Golden snapshot of the CLI render. Task 7 moves render()'s strings into present.py;
this is what catches an unintended change in what a user sees.

The snapshot holds exactly the UTF-8 bytes `render()` prints, with "\n" line endings.
Regenerate it only deliberately, after reviewing the diff, with:

    .venv/Scripts/python tests/test_render_snapshot.py --regenerate
"""
import io
import pathlib
import sys

import pytest

SHOW = "morphine,codeine,papaverine"
SNAP = pathlib.Path(__file__).parent / "snapshots" / "papaver-somniferum.render.txt"


def _render_bytes(result):
    """What render() prints, as the UTF-8 bytes main() would emit, newlines untranslated."""
    from server.chain import render
    buf = io.BytesIO()
    wrapper = io.TextIOWrapper(buf, encoding="utf-8", newline="\n")
    old, sys.stdout = sys.stdout, wrapper
    try:
        render(result, show=SHOW, top=20, live=False)
        wrapper.flush()
    finally:
        sys.stdout = old
    return buf.getvalue()


def test_render_matches_snapshot(poppy):
    # Bytes against bytes: no decoding, no newline translation, no stripping.
    assert _render_bytes(poppy) == SNAP.read_bytes()


def test_snapshot_is_lf_utf8_and_keeps_literal_markup():
    # This output stopped being pure ASCII in Task 7: render() now prints every
    # verdict's `headline`, and each one carries an em dash (U+2014) between the
    # verdict and the numbers behind it. So the em dash below is the expected
    # content, and decoding strictly is what fails loudly if one ever arrives
    # through a mangled encoding (as "â\u0080\u0094") instead of as itself.
    text = SNAP.read_bytes().decode("utf-8")
    assert "\r" not in text
    assert "—" in text
    assert "~{R}" in text  # PubChem markup is carried through verbatim, not "fixed"


def test_every_survivor_s_headline_reaches_a_reader(poppy):
    """Task 5 wrote one self-explaining sentence per verdict and Task 6 froze it
    into the result file, where render() never printed it: 259 sentences that
    reached nobody. Every one of them is on the screen now."""
    out = _render_bytes(poppy).decode("utf-8")
    survivors = [c for c in poppy["compounds"] if "dropped" not in c]
    missing = [c["identifier"] for c in survivors if c["verdict"]["headline"] not in out]
    assert missing == []
    assert len(survivors) == 259


def test_every_caveat_that_qualifies_a_verdict_reaches_a_reader(poppy):
    """A caveat qualifies the verdict, so it may not sit where the verdict is not.
    The table shows a headline for all 259 rows, so it shows their caveats too --
    except the one a NO POTENCY MEASURED headline states in its own lead."""
    from server.present import plant_view
    out = _render_bytes(poppy).decode("utf-8")
    missing = [(r["identifier"], c) for r in plant_view(poppy)["rows"]
               for c in r["verdict"]["caveats_beside"] if c not in out]
    assert missing == []


def test_render_makes_no_network_calls(poppy, capsys, monkeypatch):
    from server.chain import render
    monkeypatch.setattr("server.chain.fetch",
                        lambda *a, **k: pytest.fail("render() must not fetch"))
    render(poppy, show=SHOW, live=False)
    assert capsys.readouterr().out


if __name__ == "__main__":
    if sys.argv[1:] != ["--regenerate"]:
        sys.exit("usage: python tests/test_render_snapshot.py --regenerate")
    import json
    root = pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    data = json.loads((root / "data/results/papaver-somniferum.json").read_text("utf-8"))
    SNAP.parent.mkdir(exist_ok=True)
    SNAP.write_bytes(_render_bytes(data))
    print(f"wrote {SNAP}")
