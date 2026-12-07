"""Which committed plant a typed name means -- and nothing more than that.

The spec plans three tiers for this module: a curated alias table (tier 1), a
GBIF `/species/match` lookup (tier 2) and a disambiguation list (tier 3). Tiers
2 and 3 and the alias table are plan 4 `plant-names`; this file holds the one
tier that needs neither the network nor a file that does not exist yet:

**resolution against the plants that already have a committed result file.**

That is the honest whole of what this build can answer, so it is all this module
claims. `resolve_committed` returns a `kind` rather than a best guess, and a
typed name matching two plants comes back as `"several"` -- an ambiguous name
produces a choice, never a guess.

**Nothing here touches the network.** This module imports nothing from
`chain.py`: not `fetch`, not `run_chain`, not a step function, and no step's
name is reachable from it. It reads the entry dicts `app.py:_available()`
already built from disk and compares strings. A name this build cannot resolve
is a fact about this checkout, and the sentence `present.no_search_match` builds
says exactly that -- it is never evidence about a plant.
"""

from __future__ import annotations

# Prefix, not substring, and why.
#
# A substring rule would make "a" match every plant, "era" match *Papaver
# somniferum* through the middle of a word, and -- the reason it is actually
# wrong -- it would turn the match count into noise, because "several" is the
# answer a reader has to act on. A prefix of a name is how somebody types a name
# they know; a fragment from the middle of one is not.
#
# So a typed string matches when it is a prefix of a name the entry can be
# called by, where the names are the slug (in both its hyphenated and its spaced
# form), the scientific name, and each single word of that name. The last of
# those is what the brief requires for a genus typed alone ("papaver"), and it
# costs nothing to let the species epithet work the same way: "somniferum" is a
# word of the name a reader is looking at on the page, and refusing it would be a
# dead end over a punctuation detail. Word-start granularity, never mid-word:
# "somnif" matches, "ferum" does not.
#
# Equality is tried first and on its own. If any entry is called exactly what was
# typed, only the entries called exactly that are the match -- so
# "papaver somniferum" stays a single exact answer even on the day a longer name
# starting with those two words is committed beside it, and it can never drag a
# second plant in with it.


def _normalise(text: str) -> str:
    """Case folded, with surrounding and repeated whitespace collapsed.

    `casefold` rather than `lower`: it is the comparison Unicode defines for
    this, and plant names arrive from a form field, not from a vocabulary.
    """
    return " ".join(text.split()).casefold()


def names_of(entry: dict) -> list[str]:
    """Every name one committed result can be matched by.

    An entry whose file this build cannot read has no `query` -- `_available()`
    lists it with its slug and the reason -- so it is matched on its slug alone.
    A plant that vanished from a search because its file is stale would be the
    silent failure the schema guard exists to make loud, and it would vanish
    exactly when a reader most needs to be told the file is there.
    """
    slug = _normalise(entry["slug"])
    names = [slug, slug.replace("-", " ")]
    query = _normalise(entry.get("query") or "")
    if query:
        names.append(query)
        names.extend(query.split())
    return names


def resolve_committed(typed: str, entries: list[dict]) -> dict:
    """What a typed plant name resolves to among the committed results.

    `entries` is `app.py:_available()`'s list, in the order it built it, which is
    the order the index lists the plants in; `matches` keeps that order, because
    the order a reader is offered two plants in is not evidence about either.

    `kind` is what the caller may act on:

      "empty"     nothing was typed, so nothing was searched for
      "exact"     one committed plant, and the route may redirect to it
      "several"   more than one; the reader picks, and nothing is guessed
      "none"      no committed plant -- a fact about this checkout, not the plant

    "exact" names the outcome and not the comparison: a genus typed alone that
    reaches exactly one committed plant is an exact resolution, while a name that
    reaches two is "several" however exactly it was typed.
    """
    wanted = _normalise(typed or "")
    if not wanted:
        return {"kind": "empty", "typed": "", "matches": []}
    matches = [e for e in entries if wanted in names_of(e)]
    if not matches:
        matches = [e for e in entries
                   if any(name.startswith(wanted) for name in names_of(e))]
    kind = "none" if not matches else ("exact" if len(matches) == 1 else "several")
    return {"kind": kind, "typed": typed.strip(), "matches": matches}
