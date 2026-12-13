"""Rhea adapter: master reactions to canonical records (S2-03a, ADR 0012).

Input is a :class:`~lcbkg.sources.rhea_rdf.RheaParse` of the pinned release. Output:

* one :class:`ReactionEvent` per **Approved** master reaction, ``event_id = rhea:<id>``.
  Rhea reactions are context-free chemistry: the context is empty (unknown, never
  universal). A master reaction has no direction, so ``direction`` is ``unknown``; side L
  participants get role ``reactant`` and side R ``product`` without implying direction.
  Transport reactions carry the relative membrane side (``location_side``), never a
  compartment.
* one :class:`Evidence` per event with Rhea's PubMed citations. Coefficients that are not
  numbers (``N``, ``2n``, ``N+1``, ``N-1``) leave ``stoichiometry`` null and are kept as
  ``coefficient:<entity_id>|<role>[|<side>]`` annotations; ChEBI ids rewritten from a
  secondary id keep the cited id as ``cited_id:<primary>|<role>[|<side>]``. A status other than
  Approved, Preliminary or Obsolete quarantines the reaction (``unknown_status``).
* :class:`Entity` records for Rhea generic and polymer compounds (``rheacomp:<number>``,
  type chemical entity, no taxon). They are never mapped to ChEBI as identity: a polymer's
  underlying ChEBI id is an ``xref`` as asserted by Rhea, and a generic compound's reactive
  parts are ``has part`` existential restrictions.

ChEBI ids are resolved against a chemistry :class:`Identity` (the ChEBI dataset): primary
ids are kept, unambiguous secondary ids are rewritten, and an obsolete, ambiguous or
unknown id quarantines the whole reaction (``unresolved_identifier``). Preliminary and
obsolete reactions are filtered and counted; reactions with parse problems are quarantined
with the parser's reason code. Catalysis is added by :mod:`lcbkg.sources.rhea_catalysis`.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from lcbkg.contracts import (
    Assertion,
    Entity,
    Evidence,
    OntologyRelation,
    ReactionEvent,
    SourceManifest,
)
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.evidence import SourceAnnotation
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.reaction import Participant
from lcbkg.contracts.vocab import (
    BalanceStatus,
    EntityType,
    EpistemicStatus,
    EventType,
    ExtractionMethod,
    OntologicalLevel,
    OntologyAxiomType,
    ParticipantRole,
    ReactionDirection,
    ReviewStatus,
)
from lcbkg.normalize.ids import with_minted_id
from lcbkg.sources.rhea_rdf import RheaCompound, RheaParse, RheaParticipant, RheaReaction
from lcbkg.sources.signor_entities import Identity
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "rhea/0.1.0"
RHEACOMP = "rheacomp"
_PLACEHOLDER = "0" * 32
_ROLE = {"L": ParticipantRole.REACTANT, "R": ParticipantRole.PRODUCT}
_KIND_KEYS = {
    "SmallMolecule": "small_molecule",
    "GenericPolypeptide": "generic_polypeptide",
    "GenericPolynucleotide": "generic_polynucleotide",
    "Polymer": "polymer",
}


@dataclass(frozen=True)
class RheaSnapshot:
    """One pinned Rhea file: its config and manifest."""

    config: SourceConfig
    manifest: SourceManifest


@dataclass
class RheaResult:
    """Records, quarantine and coverage of one Rhea normalization."""

    events: list[ReactionEvent] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    relations: list[OntologyRelation] = field(default_factory=list)
    assertions: list[Assertion] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


class _UnresolvedError(ValueError):
    """A ChEBI participant id that does not resolve (message names the id and why)."""


@dataclass
class _Run:
    rdf: RheaSnapshot
    chemistry: Identity
    has_part: str
    resolution: Counter[str] = field(default_factory=Counter)
    reactive_unresolved: int = 0
    compounds: dict[str, RheaCompound] = field(default_factory=dict)

    def source(self, record_id: str, pointer: str) -> SourceRecordRef:
        return SourceRecordRef(
            source_name=self.rdf.config.resource,
            source_version=self.rdf.config.release,
            record_id=record_id,
            raw_record_pointer=f"{self.rdf.config.file_name}:{pointer}",
        )

    def resolve(self, curie: str) -> str:
        found = self.chemistry.resolve(curie)
        self.resolution[found.how] += 1
        if found.entity is None:
            raise _UnresolvedError(f"{curie} ({found.how})")
        return found.entity.entity_id


def _entity_id(compound: RheaCompound) -> str:
    if compound.kind == "SmallMolecule":
        return compound.accession
    return f"{RHEACOMP}:{compound.number}"


def _note(kind: str, entity_id: str, item: RheaParticipant) -> str:
    """Annotation name naming the participant: ``<kind>:<entity>|<role>[|<side>]``."""
    side = f"|{item.location}" if item.location else ""
    return f"{kind}:{entity_id}|{_ROLE[item.side].value}{side}"


def _participant(run: _Run, item: RheaParticipant, notes: list[SourceAnnotation]) -> Participant:
    compound = item.compound
    entity_id = _entity_id(compound)
    role = _ROLE[item.side]
    if compound.kind == "SmallMolecule":
        primary = run.resolve(entity_id)
        if primary != entity_id:
            notes.append(SourceAnnotation(name=_note("cited_id", primary, item), value=entity_id))
        entity_id = primary
    numeric = item.coefficient.isdigit()
    if not numeric:
        name = _note("coefficient", entity_id, item)
        notes.append(SourceAnnotation(name=name, value=item.coefficient))
    return Participant(
        entity_id=entity_id,
        role=role,
        stoichiometry=int(item.coefficient) if numeric else None,
        location_side=item.location,
    )


def _balance(reaction: RheaReaction) -> BalanceStatus:
    if reaction.is_balanced is False:
        return BalanceStatus.UNBALANCED
    known = all(p.coefficient.isdigit() for p in reaction.participants)
    return BalanceStatus.BALANCED if reaction.is_balanced and known else BalanceStatus.UNKNOWN


def _event(run: _Run, reaction: RheaReaction) -> tuple[ReactionEvent, Evidence]:
    notes: list[SourceAnnotation] = []
    participants = [_participant(run, p, notes) for p in reaction.participants]
    evidence = Evidence(
        schema_version=SCHEMA_VERSION,
        evidence_id=f"lcbkg:e-{_PLACEHOLDER}",
        source=run.source(f"RHEA:{reaction.rhea_id}", reaction.rhea_id),
        retrieval_date=run.rdf.manifest.retrieval_timestamp.date(),
        publication_ids=tuple(f"pubmed:{c}" for c in reaction.citations),
        extraction_method=ExtractionMethod.DATABASE_IMPORT,
        review_status=ReviewStatus.SOURCE_CURATED,
        license_id=run.rdf.config.license_id,
        source_annotations=tuple(sorted(notes, key=lambda a: (a.name, a.value))),
    )
    evidence = with_minted_id(evidence)
    event = ReactionEvent(
        schema_version=SCHEMA_VERSION,
        event_id=f"rhea:{reaction.rhea_id}",
        event_type=EventType.TRANSPORT if reaction.is_transport else EventType.BIOCHEMICAL_REACTION,
        participants=tuple(participants),
        direction=ReactionDirection.UNKNOWN,
        balance_status=_balance(reaction),
        epistemic_status=EpistemicStatus.IMPORTED_CURATED,
        evidence_ids=(evidence.evidence_id,),
    )
    return event, evidence


def _compound_records(run: _Run, compound: RheaCompound) -> tuple[Entity, list[OntologyRelation]]:
    entity_id = _entity_id(compound)
    source = run.source(compound.accession, f"Compound_{compound.number} ({compound.kind})")
    xrefs = (compound.chebi,) if compound.kind == "Polymer" and compound.chebi else ()
    entity = Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=entity_id,
        entity_type=EntityType.CHEMICAL_ENTITY,
        ontological_level=OntologicalLevel.CLASS,
        label=compound.name,
        xrefs=xrefs,
        sources=(source,),
    )
    relations = []
    for part in compound.reactive_parts:
        try:
            target = run.resolve(part)
        except _UnresolvedError:
            run.reactive_unresolved += 1
            continue
        relation = OntologyRelation(
            schema_version=SCHEMA_VERSION,
            ontology_relation_id=f"lcbkg:o-{_PLACEHOLDER}",
            subject_id=entity_id,
            axiom_type=OntologyAxiomType.EXISTENTIAL_RESTRICTION,
            relation_id=run.has_part,
            relation_label="rh:reactivePart",
            object_id=target,
            source=source,
        )
        relations.append(with_minted_id(relation))
    return entity, relations


def _quarantine(rdf: RheaSnapshot, rhea_id: str, code: str, message: str) -> Quarantined:
    return Quarantined(
        record_type="reaction_event",
        record_id=f"rhea:{rhea_id}",
        location=f"{rdf.config.file_name}:{rhea_id}",
        reason_codes=(code,),
        messages=(f"RHEA:{rhea_id}: {message}",),
    )


def _validation_codes(exc: ValidationError) -> tuple[str, str]:
    errors = exc.errors()
    codes = sorted({str(e["type"]) for e in errors})
    return codes[0], "; ".join(str(e["msg"]) for e in errors)


def normalize_reactions(
    parse: RheaParse,
    rdf: RheaSnapshot,
    *,
    chemistry: Identity,
    registry: PrefixRegistry,
    predicates: PredicateRegistry,
) -> RheaResult:
    """Normalize parsed Rhea reactions; see the module docstring for the rules."""
    run = _Run(rdf, chemistry, predicates.by_label("has part").predicate_id)
    result = RheaResult()
    counts: Counter[str] = Counter()
    problem_ids = sorted({rid for rid, _ in parse.problems}, key=int)
    for rid in problem_ids:
        codes = sorted({code for r, code in parse.problems if r == rid})
        result.quarantine.append(_quarantine(rdf, rid, codes[0], ", ".join(codes)))
    counts["quarantined"] += len(problem_ids)
    for reaction in parse.reactions:
        if reaction.status in ("Obsolete", "Preliminary"):
            counts[f"filtered_{reaction.status.lower()}"] += 1
            continue
        if reaction.status != "Approved":
            message = f"unrecognised status {reaction.status!r}"
            result.quarantine.append(_quarantine(rdf, reaction.rhea_id, "unknown_status", message))
            counts["quarantined"] += 1
            continue
        try:
            event, evidence = _event(run, reaction)
        except _UnresolvedError as exc:
            result.quarantine.append(
                _quarantine(rdf, reaction.rhea_id, "unresolved_identifier", f"ChEBI {exc}")
            )
            counts["quarantined"] += 1
            continue
        except ValidationError as exc:
            code, message = _validation_codes(exc)
            result.quarantine.append(_quarantine(rdf, reaction.rhea_id, code, message))
            counts["quarantined"] += 1
            continue
        issues = [i for p in event.participants if (i := registry.check(p.entity_id))]
        if issues:
            result.quarantine.append(
                _quarantine(rdf, reaction.rhea_id, issues[0].code, issues[0].message)
            )
            counts["quarantined"] += 1
            continue
        counts["accepted"] += 1
        result.events.append(event)
        result.evidence.append(evidence)
        for item in reaction.participants:
            if item.compound.kind != "SmallMolecule":
                run.compounds.setdefault(item.compound.accession, item.compound)
    for accession in sorted(run.compounds):
        entity, relations = _compound_records(run, run.compounds[accession])
        result.entities.append(entity)
        result.relations.extend(relations)
    _finish(result, parse, run, counts)
    return result


def _finish(result: RheaResult, parse: RheaParse, run: _Run, counts: Counter[str]) -> None:
    result.events.sort(key=lambda e: int(e.event_id.partition(":")[2]))
    result.entities.sort(key=lambda e: e.entity_id)
    result.relations.sort(key=lambda r: r.ontology_relation_id)
    result.evidence.sort(key=lambda e: e.evidence_id)
    result.quarantine.sort(key=lambda q: int((q.record_id or "rhea:0").partition(":")[2]))
    reactions = {
        "input": len(parse.reactions) + len({rid for rid, _ in parse.problems}),
        **{k: counts[k] for k in ("accepted", "filtered_preliminary", "filtered_obsolete")},
        "quarantined": counts["quarantined"],
    }
    accepted = {e.event_id for e in result.events}  # built once (was rebuilt per reaction)
    kinds: Counter[str] = Counter(
        _KIND_KEYS[p.compound.kind]
        for r in parse.reactions
        if f"rhea:{r.rhea_id}" in accepted
        for p in r.participants
    )
    result.coverage = {
        "adapter_version": ADAPTER_VERSION,
        "reactions": reactions,
        "chemistry": {
            k: run.resolution[k]
            for k in ("primary", "secondary", "obsolete", "ambiguous", "unresolved")
        },
        "participants_by_compound_kind": dict(sorted(kinds.items())),
        "compound_entities": len(result.entities),
        "has_part_relations": len(result.relations),
        "reactive_parts_unresolved": run.reactive_unresolved,
        "symbolic_coefficients": sum(
            1 for e in result.evidence for a in e.source_annotations if a.name.startswith("coef")
        ),
        "hierarchy_links_not_imported": parse.hierarchy_links,
        "parse_problems": [list(p) for p in parse.problems],
    }
