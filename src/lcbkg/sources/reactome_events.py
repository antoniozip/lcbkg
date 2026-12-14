"""Reactome adapter, event part: reactions, regulation and membership (S2-04b, ADR 0013).

Consumes a species file's :class:`BioPaxDoc` and its S2-04a entity result.

* **Reactions.** One :class:`ReactionEvent` per curated ``BiochemicalReaction`` or
  ``Degradation`` (``reactome:<stable id>``).
  - Left participants are reactants and right participants products.
  - ``Catalysis`` controllers are catalysts; ``Control`` ACTIVATION gives activators and
    INHIBITION inhibitors.
  - ``compartment_id`` is the participant's GO location.
  - ``stoichiometry`` comes from ``participantStoichiometry`` when stated, else null.
  - ``direction`` is as stated (LEFT-TO-RIGHT) and the context taxon is the file's species.
  - Transport: the same reference entity occurs on both sides in different compartments.
  - A reaction whose participant or controller S2-04a could not emit is quarantined whole
    (``participant_unavailable``). A ChEBI participant must resolve in the ChEBI dataset:
    secondary ids are rewritten, others give ``unresolved_identifier``.
* **Membership** (class-level structure stated by Reactome, imported_curated, no context):
  complex *has component* component; set *has member* member; reaction or sub-pathway
  *part of* pathway. Links to nodes that were not emitted are dropped and counted.
* **Evidence** carries the PubMed publications and, from curator credit comments, only
  their ISO dates; names are never read.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from lcbkg.contracts import Assertion, Evidence, ReactionEvent
from lcbkg.contracts.assertion import Context, Qualifiers
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.evidence import SourceAnnotation
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.reaction import Participant
from lcbkg.contracts.vocab import (
    BalanceStatus,
    EpistemicStatus,
    EventType,
    ExtractionMethod,
    ParticipantRole,
    ReactionDirection,
    ReviewStatus,
)
from lcbkg.normalize.ids import with_minted_id
from lcbkg.sources.reactome import EVENT_CLASSES, ReactomeEntities, ReactomeSnapshot
from lcbkg.sources.reactome_biopax import BioPaxDoc
from lcbkg.sources.signor_entities import Identity
from lcbkg.validate.dataset import Quarantined

_PLACEHOLDER = "0" * 32
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CREDIT = ("Authored:", "Reviewed:", "Edited:", "Revised:", "Created:", "Modified:")
_CONTROL_ROLE = {
    ("Catalysis", "ACTIVATION"): ParticipantRole.CATALYST,
    ("Control", "ACTIVATION"): ParticipantRole.ACTIVATOR,
    ("Control", "INHIBITION"): ParticipantRole.INHIBITOR,
}


@dataclass
class ReactomeEvents:
    """Events, membership assertions, evidence, quarantine and coverage of one file."""

    events: list[ReactionEvent] = field(default_factory=list)
    assertions: list[Assertion] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


class _Unavailable(ValueError):  # noqa: N818 - carries a reason code
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def species_taxon(doc: BioPaxDoc, file_name: str) -> str | None:
    """NCBI taxon of the file's species: the ``BioSource`` named like the file."""
    wanted = file_name.removesuffix(".owl").replace("_", " ")
    for rid in doc.of("BioSource"):
        el = doc.get(rid)
        if el is not None and el.first("name") == wanted:
            ids = doc.xrefs(rid, "NCBI Taxonomy")
            return f"NCBITaxon:{ids[0]}" if ids else None
    return None


class _Builder:
    def __init__(
        self,
        doc: BioPaxDoc,
        file_name: str,
        entities: ReactomeEntities,
        snapshot: ReactomeSnapshot,
        chemistry: Identity,
    ) -> None:
        self.doc = doc
        self.file_name = file_name
        self.entities = entities
        self.snapshot = snapshot
        self.chemistry = chemistry
        self.counts: dict[str, Counter[str]] = defaultdict(Counter)

    def pointer(self, rid: str) -> str:
        return f"{self.snapshot.config.file_name}:{self.file_name}#{rid}"

    def resolve(self, rid: str) -> str:
        """Entity id of a used physical entity, or raise why it is unavailable."""
        if rid in self.entities.problems:
            stable = self.doc.stable_id(rid) or rid
            raise _Unavailable(
                "participant_unavailable", f"{stable} ({self.entities.problems[rid]})"
            )
        entity_id = self.entities.by_rid.get(rid)
        if entity_id is None:
            raise _Unavailable("participant_unavailable", f"{rid} (not normalized)")
        if entity_id.startswith("CHEBI:"):
            found = self.chemistry.resolve(entity_id)
            self.counts["chemistry"][found.how] += 1
            if found.entity is None:
                raise _Unavailable("unresolved_identifier", f"{entity_id} ({found.how})")
            return found.entity.entity_id
        return entity_id

    def evidence(self, rid: str, notes: list[SourceAnnotation]) -> Evidence:
        stable = self.doc.stable_id(rid)
        dates = sorted(
            {d for c in self.doc.comments(rid) if c.startswith(_CREDIT) for d in _DATE.findall(c)}
        )
        if dates:
            notes = [*notes, SourceAnnotation(name="reviewed_dates", value=",".join(dates))]
        config = self.snapshot.config
        record = Evidence(
            schema_version=SCHEMA_VERSION,
            evidence_id=f"lcbkg:e-{_PLACEHOLDER}",
            source=SourceRecordRef(
                source_name=config.resource,
                source_version=config.release,
                record_id=stable or rid,
                raw_record_pointer=self.pointer(rid),
            ),
            retrieval_date=self.snapshot.manifest.retrieval_timestamp.date(),
            publication_ids=tuple(self.doc.publications(rid)),
            extraction_method=ExtractionMethod.DATABASE_IMPORT,
            review_status=ReviewStatus.SOURCE_CURATED,
            license_id=config.license_id,
            source_annotations=tuple(sorted(notes, key=lambda a: (a.name, a.value))),
        )
        return with_minted_id(record)


def _stoichiometry(doc: BioPaxDoc, rid: str) -> dict[str, int]:
    el = doc.get(rid)
    out: dict[str, int] = {}
    for sid in el.all("participantStoichiometry") if el is not None else []:
        s = doc.get(sid)
        value = s.first("stoichiometricCoefficient") if s is not None else None
        entity = s.first("physicalEntity") if s is not None else None
        if entity and value:
            try:
                number = float(value)
            except ValueError:
                continue
            if number > 0 and number.is_integer():
                out[entity] = int(number)
    return out


def _reference(doc: BioPaxDoc, rid: str) -> str:
    el = doc.get(rid)
    return (el.first("entityReference") if el is not None else None) or rid


def _controllers(
    doc: BioPaxDoc, counts: Counter[str]
) -> dict[str, list[tuple[ParticipantRole, str]]]:
    """Controllers per controlled curated event; everything else is counted (ruling 3)."""
    events = {r for t in EVENT_CLASSES for r in doc.of(t) if not doc.is_inferred(r)}
    out: dict[str, list[tuple[ParticipantRole, str]]] = defaultdict(list)
    for tag in ("Catalysis", "Control"):
        for cid in doc.of(tag):
            el = doc.get(cid)
            assert el is not None
            stated = el.first("controlType")
            role = _CONTROL_ROLE.get((tag, stated or ""))
            if role is None:
                counts[f"control_type:{tag}:{stated or '<none>'}"] += 1
                continue
            for target in el.all("controlled"):
                if target in events:
                    out[target] += [(role, c) for c in el.all("controller")]
                    continue
                t = doc.get(target)
                kind = t.tag if t is not None else "missing"
                inferred = t is not None and t.tag in EVENT_CLASSES and doc.is_inferred(target)
                counts["target:inferred_event" if inferred else f"target:{kind}"] += 1
    return out


def _reaction(
    b: _Builder, rid: str, taxon: str | None, controls: list[tuple[ParticipantRole, str]]
) -> tuple[ReactionEvent, Evidence]:
    doc = b.doc
    el = doc.get(rid)
    assert el is not None
    stable = doc.stable_id(rid)
    if stable is None:
        raise _Unavailable("missing_stable_id", f"{rid} has no Reactome stable id")
    stoich = _stoichiometry(doc, rid)
    sides = [(ParticipantRole.REACTANT, p) for p in el.all("left")]
    sides += [(ParticipantRole.PRODUCT, p) for p in el.all("right")]
    participants: dict[tuple[str, str, str | None], Participant] = {}
    for role, prid in [*sides, *controls]:
        entity_id = b.resolve(prid)
        compartment = doc.compartment(prid)
        key = (entity_id, role.value, compartment)
        coefficient = (
            stoich.get(prid)
            if role in (ParticipantRole.REACTANT, ParticipantRole.PRODUCT)
            else None
        )
        if key in participants and participants[key].stoichiometry is not None:
            continue
        participants[key] = Participant(
            entity_id=entity_id, role=role, stoichiometry=coefficient, compartment_id=compartment
        )
    left = {(_reference(doc, p), doc.compartment(p)) for p in el.all("left")}
    right = {(_reference(doc, p), doc.compartment(p)) for p in el.all("right")}
    moved = any(r == rr and c != cc for r, c in left for rr, cc in right)
    stated = el.first("conversionDirection")
    direction = (
        ReactionDirection.LEFT_TO_RIGHT if stated == "LEFT-TO-RIGHT" else ReactionDirection.UNKNOWN
    )
    if direction is ReactionDirection.UNKNOWN:
        b.counts["direction"][stated or "<none>"] += 1
    notes = (
        [SourceAnnotation(name="bioPAX_class", value=el.tag)]
        if el.tag != "BiochemicalReaction"
        else []
    )
    evidence = b.evidence(rid, notes)
    event = ReactionEvent(
        schema_version=SCHEMA_VERSION,
        event_id=f"reactome:{stable}",
        event_type=EventType.TRANSPORT if moved else EventType.BIOCHEMICAL_REACTION,
        participants=tuple(
            sorted(
                participants.values(),
                key=lambda p: (p.role.value, p.entity_id, p.compartment_id or ""),
            )
        ),
        direction=direction,
        balance_status=BalanceStatus.UNKNOWN,
        context=Context(taxon_id=taxon),
        epistemic_status=EpistemicStatus.IMPORTED_CURATED,
        evidence_ids=(evidence.evidence_id,),
    )
    return event, evidence


def _quarantine(b: _Builder, rid: str, code: str, message: str) -> Quarantined:
    stable = b.doc.stable_id(rid)
    return Quarantined(
        record_type="reaction_event",
        record_id=f"reactome:{stable}" if stable else rid,
        location=b.pointer(rid),
        reason_codes=(code,),
        messages=(message,),
    )


def normalize_events(
    doc: BioPaxDoc,
    file_name: str,
    entities: ReactomeEntities,
    snapshot: ReactomeSnapshot,
    *,
    chemistry: Identity,
    predicates: PredicateRegistry,
) -> ReactomeEvents:
    """Events and membership of one species file (see the module docstring)."""
    b = _Builder(doc, file_name, entities, snapshot, chemistry)
    taxon = species_taxon(doc, file_name)
    controls = _controllers(doc, b.counts["controls_not_imported"])
    result = ReactomeEvents()
    emitted_rids: dict[str, str] = {}
    for tag in EVENT_CLASSES:
        for rid in doc.of(tag):
            if doc.is_inferred(rid):
                continue
            b.counts[tag]["curated"] += 1
            try:
                event, evidence = _reaction(b, rid, taxon, controls.get(rid, []))
            except _Unavailable as exc:
                b.counts[tag]["quarantined"] += 1
                result.quarantine.append(_quarantine(b, rid, exc.code, str(exc)))
                continue
            except ValidationError as exc:
                b.counts[tag]["quarantined"] += 1
                code = sorted({str(e["type"]) for e in exc.errors()})[0]
                result.quarantine.append(_quarantine(b, rid, code, str(exc.errors()[0]["msg"])))
                continue
            b.counts[tag]["emitted"] += 1
            result.events.append(event)
            result.evidence.append(evidence)
            emitted_rids[rid] = event.event_id
    _membership(b, result, predicates, emitted_rids, taxon)
    _finish(b, result, taxon)
    return result


def _link(
    b: _Builder,
    result: ReactomeEvents,
    subject: str,
    predicate: str,
    target: str,
    evidence_id: str,
    taxon: str | None = None,
) -> None:
    assertion = Assertion(
        schema_version=SCHEMA_VERSION,
        assertion_id=f"lcbkg:a-{_PLACEHOLDER}",
        subject_id=subject,
        predicate_id=predicate,
        object_id=target,
        context=Context(taxon_id=taxon),
        qualifiers=Qualifiers(epistemic_status=EpistemicStatus.IMPORTED_CURATED),
        evidence_ids=(evidence_id,),
    )
    result.assertions.append(with_minted_id(assertion))


def _drop_reason(b: _Builder, rid: str) -> str:
    """Why a pathway component has no emitted node (for the split drop counter)."""
    el = b.doc.get(rid)
    if el is None:
        return "missing"
    if el.tag in (*EVENT_CLASSES, "Pathway") and b.doc.is_inferred(rid):
        return "inferred"
    if el.tag in EVENT_CLASSES:
        return "reaction_quarantined"
    if el.tag == "Pathway":
        return "pathway_not_emitted"
    return f"not_imported:{el.tag}"


def _membership(
    b: _Builder,
    result: ReactomeEvents,
    predicates: PredicateRegistry,
    emitted: dict[str, str],
    taxon: str | None,
) -> None:
    doc, by_rid = b.doc, b.entities.by_rid
    has_component = predicates.by_label("has component").predicate_id
    has_member = predicates.by_label("has member").predicate_id
    part_of = predicates.by_label("part of").predicate_id
    for rid, entity_id in sorted(by_rid.items()):
        el = doc.get(rid)
        if el is None or not entity_id.startswith("reactome:"):
            continue
        links: list[tuple[str, str, str]] = []
        if el.tag == "Pathway":
            for comp in el.all("pathwayComponent"):
                target = emitted.get(comp) or (
                    by_rid.get(comp)
                    if (c := doc.get(comp)) is not None and c.tag == "Pathway"
                    else None
                )
                if target is None:
                    b.counts["links_dropped"][f"part_of:{_drop_reason(b, comp)}"] += 1
                    continue
                links.append((target, part_of, entity_id))
        else:
            kind = "memberPhysicalEntity" if el.all("memberPhysicalEntity") else "component"
            predicate = has_member if kind == "memberPhysicalEntity" else has_component
            for part in el.all(kind):
                try:
                    links.append((entity_id, predicate, b.resolve(part)))
                except _Unavailable:
                    b.counts["links_dropped"][kind] += 1
        if not links:
            continue
        evidence = b.evidence(rid, [])
        result.evidence.append(evidence)
        # A pathway's membership is stated for the file's species (design: pathway taxon in
        # the context of its membership); complex/set structure stays context-free.
        context_taxon = taxon if el.tag == "Pathway" else None
        for subject, predicate, target in links:
            _link(b, result, subject, predicate, target, evidence.evidence_id, context_taxon)


def _finish(b: _Builder, result: ReactomeEvents, taxon: str | None) -> None:
    result.events.sort(key=lambda e: e.event_id)
    result.assertions = sorted(
        {a.assertion_id: a for a in result.assertions}.values(), key=lambda a: a.assertion_id
    )
    result.evidence = sorted(
        {e.evidence_id: e for e in result.evidence}.values(), key=lambda e: e.evidence_id
    )
    result.quarantine.sort(key=lambda q: (str(q.record_id), q.reason_codes))
    reasons = Counter(c for q in result.quarantine for c in q.reason_codes)
    predicates = Counter(a.predicate_id for a in result.assertions)
    result.coverage = {
        "species_taxon": taxon,
        "events": {
            t: {k: b.counts[t][k] for k in ("curated", "emitted", "quarantined")}
            for t in EVENT_CLASSES
        },
        "event_types": dict(sorted(Counter(e.event_type.value for e in result.events).items())),
        "direction_not_stated": dict(sorted(b.counts["direction"].items())),
        "quarantine_reasons": dict(sorted(reasons.items())),
        "chemistry": {
            k: b.counts["chemistry"][k]
            for k in ("primary", "secondary", "unresolved", "ambiguous", "obsolete")
        },
        "membership_by_predicate": dict(sorted(predicates.items())),
        "links_dropped": dict(sorted(b.counts["links_dropped"].items())),
        "controls_not_imported": dict(sorted(b.counts["controls_not_imported"].items())),
    }
