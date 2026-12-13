"""Cut an offline Reactome BioPAX fixture from a pinned species file (S2-04a).

Usage (on a machine holding the pinned biopax.zip, members extracted to a scratch dir):

    uv run python scripts/cut_reactome_fixture.py SPECIES_OWL OUT_OWL \\
        --events BiochemicalReaction1,... [--pathways Pathway1783,...]

Writes every element reachable from the given events by ``rdf:resource`` links, plus the
``Catalysis``/``Control`` elements whose ``controlled`` is one of them (those links point
backwards). Listed pathways are included with their ``pathwayComponent`` restricted to cut
events and pathways; ``pathwayOrder``/``nextStep``/``stepProcess`` are never followed (they
would pull in the whole pathway). Element XML is copied verbatim apart from that pruning
and one scrub: curator credit comments (``Authored:``/``Reviewed:``/``Edited:``/``Revised:``)
and publication ``author`` fields are removed, so no person's name enters the repository.
"""

from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

BP = "http://www.biopax.org/release/biopax-level3.owl#"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
NOT_FOLLOWED = {"pathwayComponent", "pathwayOrder", "nextStep", "stepProcess"}
CREDIT = ("Authored:", "Reviewed:", "Edited:", "Revised:", "Created:", "Modified:")


def _scrub(el: ET.Element) -> None:
    """Remove curator credit comments and publication author names."""
    for child in list(el):
        name = _local(child.tag)
        text = (child.text or "").strip()
        if name == "author" or (name == "comment" and text.startswith(CREDIT)):
            el.remove(child)


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("owl", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--events", required=True)
    parser.add_argument("--pathways", default="")
    args = parser.parse_args()
    ET.register_namespace("bp", BP)
    ET.register_namespace("rdf", RDF)
    ET.register_namespace("owl", "http://www.w3.org/2002/07/owl#")
    ET.register_namespace("xsd", "http://www.w3.org/2001/XMLSchema#")
    root = ET.parse(args.owl).getroot()
    by_id = {el.get(f"{{{RDF}}}ID"): el for el in root if el.get(f"{{{RDF}}}ID")}
    events = [e for e in args.events.split(",") if e]
    pathways = [p for p in args.pathways.split(",") if p]
    controls = [
        rid
        for rid, el in by_id.items()
        if _local(el.tag) in ("Catalysis", "Control")
        and any(c.get(f"{{{RDF}}}resource", "").lstrip("#") in events for c in el)
    ]
    keep: set[str] = set()
    todo = [*events, *controls, *pathways]
    while todo:
        rid = todo.pop()
        if rid in keep or rid not in by_id:
            continue
        keep.add(rid)
        for child in by_id[rid]:
            if _local(child.tag) in NOT_FOLLOWED:
                continue
            ref = child.get(f"{{{RDF}}}resource", "")
            if ref.startswith("#"):
                todo.append(ref[1:])
    out = ET.Element(root.tag, root.attrib)
    for el in root:  # file order, verbatim
        rid = el.get(f"{{{RDF}}}ID")
        if rid not in keep:
            if rid is None and not len(out):  # e.g. the owl:Ontology header
                out.append(el)
            continue
        if rid in pathways:
            for child in list(el):
                ref = child.get(f"{{{RDF}}}resource", "").lstrip("#")
                if _local(child.tag) in NOT_FOLLOWED and ref not in keep:
                    el.remove(child)
        _scrub(el)
        out.append(el)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(out).write(args.out, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    main()
