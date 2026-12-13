"""Cut the offline ChEBI test fixture from a pinned release (S2-03b).

Usage (on a machine holding an uncompressed copy of the pinned chebi.obo):

    uv run python scripts/cut_chebi_fixture.py CHEBI_OBO OUT_OBO --seeds CHEBI:15422,...

Writes the header, every ``[Typedef]`` stanza and the ``[Term]`` stanzas of the seeds'
closure: conjugate acid/base families (both directions, transitively), then ``is_a``
ancestors. The stanzas are copied verbatim. This closure is implemented independently of
``lcbkg.sources.chebi`` so that the fixture checks the adapter rather than mirroring it.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

CONJUGATE = re.compile(r"^relationship: (RO:\d+) (CHEBI:\d+)")
IS_A = re.compile(r"^is_a: (CHEBI:\d+)")


def _stanzas(text: str) -> tuple[str, list[str]]:
    parts = re.split(r"\n(?=\[(?:Term|Typedef)\]\n)", text)
    return parts[0], parts[1:]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("obo", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seeds", required=True)
    args = parser.parse_args()
    header, stanzas = _stanzas(args.obo.read_text(encoding="utf-8"))
    typedefs = [s for s in stanzas if s.startswith("[Typedef]")]
    conjugate_ids = {
        m.group(1)
        for s in typedefs
        if (m := re.search(r"^id: (\S+)$", s, re.M))
        and re.search(r"^name: is conjugate (acid|base) of$", s, re.M)
    }
    terms: dict[str, str] = {}
    for s in stanzas:
        if s.startswith("[Term]") and (m := re.search(r"^id: (CHEBI:\d+)$", s, re.M)):
            terms[m.group(1)] = s
    partners: dict[str, set[str]] = {}
    for tid, s in terms.items():
        for line in s.splitlines():
            m = CONJUGATE.match(line)
            if m and m.group(1) in conjugate_ids:
                partners.setdefault(tid, set()).add(m.group(2))
                partners.setdefault(m.group(2), set()).add(tid)
    todo = [s for s in args.seeds.split(",") if s in terms]
    family: set[str] = set()
    while todo:
        tid = todo.pop()
        if tid not in family:
            family.add(tid)
            todo += sorted(partners.get(tid, ()))
    keep = set(family)
    todo = sorted(family)
    while todo:
        for line in terms[todo.pop()].splitlines():
            m = IS_A.match(line)
            if m and m.group(1) not in keep and m.group(1) in terms:
                keep.add(m.group(1))
                todo.append(m.group(1))
    body = [terms[t].rstrip("\n") for t in sorted(keep, key=lambda c: int(c.split(":")[1]))]
    text = "\n\n".join([header.rstrip("\n"), *body, *(t.rstrip("\n") for t in typedefs)])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
