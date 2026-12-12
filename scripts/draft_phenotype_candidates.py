"""Candidate GO processes for each SIGNOR phenotype (drafting aid, S2-02f, ADR 0011).

Prints, per distinct SIGNOR phenotype: its name and description, and GO biological
process candidates from the pinned GO OBO file: label match, EXACT-synonym match,
word-for-word definition match, and the best label-token overlaps. Nothing printed here
is a mapping; every table row is a separate judgement. Usage:

    python scripts/draft_phenotype_candidates.py PHENOTYPES.csv GO.obo > candidates.txt
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

STOP = {"of", "the", "and", "in", "to", "a", "process", "cell", "cellular", "regulation"}


def _norm(text: str) -> str:
    return re.sub(r"[\s_]+", " ", text.strip().lower())


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", _norm(text)) if t not in STOP}


def _terms(obo: Path) -> list[dict[str, object]]:
    terms: list[dict[str, object]] = []
    cur: dict[str, object] | None = None
    for line in obo.read_text("utf-8").splitlines():
        if line == "[Term]":
            cur = {"syn": []}
            terms.append(cur)
        elif line.startswith("["):
            cur = None
        elif cur is not None:
            key, _, value = line.partition(": ")
            if key == "id":
                cur["id"] = value
            elif key == "name":
                cur["name"] = value
            elif key == "namespace":
                cur["ns"] = value
            elif key == "def":
                cur["def"] = value.split('" [', 1)[0].lstrip('"')
            elif key == "synonym" and " EXACT" in value:
                cur["syn"].append(value.split('" ', 1)[0].lstrip('"'))  # type: ignore[union-attr]
            elif key == "is_obsolete" and value == "true":
                cur["obsolete"] = True
    return [t for t in terms if t.get("ns") == "biological_process" and not t.get("obsolete")]


def main(phenotypes: Path, obo: Path) -> None:
    with phenotypes.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle, delimiter=";")
        next(reader)
        rows = {r[0].strip(): (r[1].strip(), r[2].strip()) for r in reader}
    terms = _terms(obo)
    for sid in sorted(rows, key=lambda s: int(s.split("PH")[1])):
        name, desc = rows[sid]
        key, want = _norm(name), _tokens(name)
        label = [t for t in terms if _norm(str(t["name"])) == key]
        syn = [t for t in terms if key in {_norm(s) for s in t["syn"]}]  # type: ignore[union-attr]
        defn = [t for t in terms if desc and _norm(str(t.get("def", ""))) == _norm(desc)]
        scored = sorted(
            terms,
            key=lambda t: (-len(want & _tokens(str(t["name"]))), len(str(t["name"])), t["id"]),
        )
        near = [t for t in scored[:6] if want & _tokens(str(t["name"]))]
        sys.stdout.write(f"## {sid}\t{name}\n   desc: {desc[:300]}\n")
        for tag, found in (("LABEL", label), ("EXSYN", syn), ("DEF", defn), ("NEAR", near)):
            for t in found:
                d = str(t.get("def", ""))[:220]
                sys.stdout.write(f"   {tag}\t{t['id']}\t{t['name']}\n      def: {d}\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
