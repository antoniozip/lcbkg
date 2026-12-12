"""Parse the Rhea RDF/XML release into plain records (S2-03a, ADR 0012).

No canonical records are built here; :mod:`lcbkg.sources.rhea` does that. The model read
from the release (Rhea RDF documentation, release 143):

* A **master reaction** is a node ``rh:<digits>`` that is ``rdfs:subClassOf rh:Reaction``.
  It has a status (``rh:Approved``/``rh:Preliminary``/``rh:Obsolete``), ``rh:isTransport``,
  ``rh:isChemicallyBalanced``, ``rh:equation``, PubMed ``rh:citation`` links and two sides
  ``<id>_L`` / ``<id>_R``. Obsolete reactions have no sides.
* A side links each participant through a property that encodes the coefficient:
  ``rh:contains<n>``, ``rh:containsN``, ``rh:contains2n``, ``rh:containsNplus1``,
  ``rh:containsNminus1``. The plain ``rh:contains`` repeats the link without a coefficient
  and is ignored.
* A participant has ``rh:compound`` and, in transport reactions, ``rh:location``
  (``rh:In``/``rh:Out``: relative membrane sides, not compartments).
* A compound is ``rdfs:subClassOf`` one of ``rh:SmallMolecule`` (with ``rh:chebi``),
  ``rh:GenericPolypeptide`` / ``rh:GenericPolynucleotide`` (reactive parts with
  ``rh:chebi``) or ``rh:Polymer`` (``rh:underlyingChebi``).
* A master reaction that is ``rdfs:subClassOf`` another master is a specific instance of a
  general reaction; such links are counted, not imported.

Malformed reactions are reported as ``(rhea_id, reason_code)`` problems and left out of
``reactions``; nothing is silently skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from rdflib import RDFS, Graph, URIRef
from rdflib.term import Node

RH = "http://rdf.rhea-db.org/"
OBO = "http://purl.obolibrary.org/obo/"
PUBMED = "http://rdf.ncbi.nlm.nih.gov/pubmed/"
KINDS = ("SmallMolecule", "GenericPolypeptide", "GenericPolynucleotide", "Polymer")
SYMBOLIC = {"containsN": "N", "contains2n": "2n", "containsNplus1": "N+1", "containsNminus1": "N-1"}
_NUMERIC = re.compile(r"contains(\d+)")


def _rh(local: str) -> URIRef:
    return URIRef(RH + local)


@dataclass(frozen=True)
class RheaCompound:
    """A Rhea compound as stated in the release."""

    number: str
    accession: str
    kind: str
    name: str | None
    chebi: str | None
    reactive_parts: tuple[str, ...]


@dataclass(frozen=True)
class RheaParticipant:
    """A compound on one side of a master reaction with its coefficient as stated."""

    compound: RheaCompound
    side: Literal["L", "R"]
    coefficient: str
    location: Literal["in", "out"] | None


@dataclass(frozen=True)
class RheaReaction:
    """A master reaction (direction unspecified by definition)."""

    rhea_id: str
    status: str
    is_transport: bool | None
    is_balanced: bool | None
    equation: str | None
    citations: tuple[str, ...]
    participants: tuple[RheaParticipant, ...]


@dataclass
class RheaParse:
    """Parsed master reactions, structural problems and the uncounted hierarchy links."""

    reactions: list[RheaReaction] = field(default_factory=list)
    problems: list[tuple[str, str]] = field(default_factory=list)
    hierarchy_links: int = 0


class _ProblemError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _local(node: Node | None, prefix: str = RH) -> str | None:
    text = str(node) if node is not None else ""
    return text[len(prefix) :] if text.startswith(prefix) else None


def _chebi(node: Node | None) -> str | None:
    local = _local(node, OBO)
    return local.replace("_", ":", 1) if local and local.startswith("CHEBI_") else None


def _bool(graph: Graph, subject: URIRef, prop: str) -> bool | None:
    value = graph.value(subject, _rh(prop))
    return None if value is None else str(value) == "true"


def _str(graph: Graph, subject: Node, prop: str) -> str | None:
    value = graph.value(subject, _rh(prop))
    return None if value is None else str(value)


def _compound(graph: Graph, node: Node) -> RheaCompound:
    kinds = sorted(
        k for k in (_local(o) for o in graph.objects(node, RDFS.subClassOf)) if k in KINDS
    )
    accession = _str(graph, node, "accession")
    if len(kinds) != 1 or accession is None:
        raise _ProblemError("unknown_compound_class")
    parts = {_chebi(graph.value(p, _rh("chebi"))) for p in graph.objects(node, _rh("reactivePart"))}
    chebi = _chebi(graph.value(node, _rh("chebi"))) or _chebi(
        graph.value(node, _rh("underlyingChebi"))
    )
    return RheaCompound(
        number=accession.partition(":")[2],
        accession=accession,
        kind=kinds[0],
        name=_str(graph, node, "name"),
        chebi=chebi,
        reactive_parts=tuple(sorted(p for p in parts if p)),
    )


def _coefficient(prop: str) -> str | None:
    """Coefficient encoded by a side property; ``None`` for the plain ``contains`` link."""
    if prop == "contains":
        return None
    if prop in SYMBOLIC:
        return SYMBOLIC[prop]
    numeric = _NUMERIC.fullmatch(prop)
    if numeric is None or numeric.group(1).startswith("0"):
        raise _ProblemError("unknown_coefficient_property")
    return numeric.group(1)


def _participants(graph: Graph, master: URIRef, rhea_id: str) -> tuple[RheaParticipant, ...]:
    sides = {_local(s) for s in graph.objects(master, _rh("side"))}
    if sides != {f"{rhea_id}_L", f"{rhea_id}_R"}:
        raise _ProblemError("missing_side")
    out: list[RheaParticipant] = []
    for side_name in sorted(s for s in sides if s):
        side: Literal["L", "R"] = "L" if side_name.endswith("_L") else "R"
        for prop, participant in graph.predicate_objects(_rh(side_name)):
            local = _local(prop)
            if local is None or not local.startswith("contains"):
                continue
            coefficient = _coefficient(local)
            if coefficient is None:
                continue
            compound = graph.value(participant, _rh("compound"))
            if compound is None:
                raise _ProblemError("participant_without_compound")
            where = _local(graph.value(participant, _rh("location")))
            location: Literal["in", "out"] | None = (
                "in" if where == "In" else "out" if where == "Out" else None
            )
            if where is not None and location is None:
                raise _ProblemError("unknown_location")
            out.append(RheaParticipant(_compound(graph, compound), side, coefficient, location))
    if not out:
        raise _ProblemError("missing_side")
    return tuple(sorted(out, key=lambda p: (p.side, p.compound.accession, p.location or "")))


def _reaction(graph: Graph, master: URIRef, rhea_id: str) -> RheaReaction:
    status = _local(graph.value(master, _rh("status"))) or "unknown"
    citations = sorted(
        c for c in (_local(o, PUBMED) for o in graph.objects(master, _rh("citation"))) if c
    )
    participants = () if status == "Obsolete" else _participants(graph, master, rhea_id)
    return RheaReaction(
        rhea_id=rhea_id,
        status=status,
        is_transport=_bool(graph, master, "isTransport"),
        is_balanced=_bool(graph, master, "isChemicallyBalanced"),
        equation=_str(graph, master, "equation"),
        citations=tuple(citations),
        participants=participants,
    )


def parse_rhea_rdf(data: bytes) -> RheaParse:
    """Parse uncompressed Rhea RDF/XML bytes.

    Raises:
        ValueError: if the bytes are not parseable RDF/XML.
    """
    graph = Graph()
    try:
        graph.parse(data=data, format="xml")
    except Exception as exc:  # rdflib raises several parser-specific types
        raise ValueError(f"Rhea RDF/XML could not be parsed: {exc}") from exc
    masters = {
        s: local
        for s in graph.subjects(RDFS.subClassOf, _rh("Reaction"))
        if isinstance(s, URIRef) and (local := _local(s)) is not None and local.isdigit()
    }
    result = RheaParse()
    for master, rhea_id in sorted(masters.items(), key=lambda kv: int(kv[1])):
        result.hierarchy_links += sum(
            1 for o in graph.objects(master, RDFS.subClassOf) if o in masters
        )
        try:
            result.reactions.append(_reaction(graph, master, rhea_id))
        except _ProblemError as problem:
            result.problems.append((rhea_id, problem.code))
            for extra in _extra_problems(graph, master, rhea_id, problem.code):
                result.problems.append((rhea_id, extra))
    result.problems.sort()
    return result


def _extra_problems(graph: Graph, master: URIRef, rhea_id: str, first: str) -> list[str]:
    """Other structural problems of a reaction already rejected for ``first``."""
    found: set[str] = set()
    for side in graph.objects(master, _rh("side")):
        for prop, participant in graph.predicate_objects(side):
            local = _local(prop) or ""
            if not local.startswith("contains"):
                continue
            try:
                _coefficient(local)
                compound = graph.value(participant, _rh("compound"))
                if compound is not None:
                    _compound(graph, compound)
            except _ProblemError as problem:
                found.add(problem.code)
    found.discard(first)
    return sorted(found)


def seed_chebi_ids(parse: RheaParse) -> set[str]:
    """Every ChEBI id cited by an Approved reaction (participants, polymers, reactive parts)."""
    seeds: set[str] = set()
    for reaction in parse.reactions:
        if reaction.status != "Approved":
            continue
        for participant in reaction.participants:
            compound = participant.compound
            if compound.kind == "SmallMolecule":
                seeds.add(compound.accession)
            if compound.chebi:
                seeds.add(compound.chebi)
            seeds.update(compound.reactive_parts)
    return seeds
