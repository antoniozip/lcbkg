"""Cut the offline Rhea test fixture from a pinned release (S2-03a).

Usage (on a machine holding the pinned snapshots):

    uv run python scripts/cut_rhea_fixture.py RDF_GZ DIRECTIONS_TSV CATALYSIS_TSV OUT_DIR \\
        --reactions 10736,14685,... --catalysis 10736:O97959,...

Writes ``rhea_mini.rdf`` (the subgraph reachable from the given master reactions through
sides, participants, compounds and reactive parts; RDF/XML as serialized by rdflib),
``rhea_directions_mini.tsv`` (header + rows of the given masters) and
``rhea2uniprot_mini.tsv`` (header + every row of the given master/accession pairs).
Rows not cut from the release (synthetic test rows) are appended by hand and listed in
``tests/fixtures/rhea/README.md``.
"""

from __future__ import annotations

import argparse
import gzip
from pathlib import Path

from rdflib import Graph, URIRef

RH = "http://rdf.rhea-db.org/"
#: Rhea nodes followed from a reaction: sides, participants, compounds, reactive parts.
FOLLOW = ("side", "contains", "transformableTo", "compound", "reactivePart")


def _subgraph(full: Graph, masters: list[str]) -> Graph:
    out = Graph()
    out.bind("rh", RH)
    todo = [URIRef(RH + m) for m in masters]
    seen: set[URIRef] = set()
    while todo:
        node = todo.pop()
        if node in seen:
            continue
        seen.add(node)
        for p, o in full.predicate_objects(node):
            out.add((node, p, o))
            local = str(p)[len(RH) :] if str(p).startswith(RH) else ""
            if isinstance(o, URIRef) and local.startswith(FOLLOW):
                todo.append(o)
    return out


def _rows(path: Path, keep: object) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = [lines[0]] + [line for line in lines[1:] if keep(line.split("\t"))]  # type: ignore[operator]
    return "\n".join(kept) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rdf_gz", type=Path)
    parser.add_argument("directions", type=Path)
    parser.add_argument("catalysis", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--reactions", required=True, help="Comma-separated master ids.")
    parser.add_argument("--catalysis-pairs", required=True, help="master:accession,...")
    args = parser.parse_args()
    masters = args.reactions.split(",")
    pairs = {tuple(p.split(":")) for p in args.catalysis_pairs.split(",")}
    full = Graph()
    with gzip.open(args.rdf_gz) as handle:
        full.parse(handle, format="xml")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    rdf = _subgraph(full, masters).serialize(format="pretty-xml")
    (args.out_dir / "rhea_mini.rdf").write_text(rdf, encoding="utf-8")
    directions = _rows(args.directions, lambda r: r[0] in masters)
    (args.out_dir / "rhea_directions_mini.tsv").write_text(directions, encoding="utf-8")
    catalysis = _rows(args.catalysis, lambda r: (r[2], r[3]) in pairs)
    (args.out_dir / "rhea2uniprot_mini.tsv").write_text(catalysis, encoding="utf-8")


if __name__ == "__main__":
    main()
