"""``lcbkg source normalize`` for Reactome: every species file of the pinned zip (S2-04b).

Writes ``<output>/<species>/`` (entities, reaction events, membership assertions,
evidence, quarantine, coverage) for each species file and ``<output>/shared/`` holding the
entities that are not one file's own: ``R-ALL`` entities and any entity found in several
files (e.g. pathogen proteins in host files), with their membership assertions merged by
id (evidence of every file kept) and the evidence only they use (:func:`partition_shared`).
The alphabetically first file's copy wins; differing copies are counted in coverage.
The snapshot manifest is written once, in ``shared``; a copy per species would collide
at build (``duplicate_id``). Everything is written into a
staging directory renamed into place at the end, so a failure leaves no partial tree.
"""

from __future__ import annotations

import argparse
import dataclasses
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from lcbkg.contracts import Assertion, Entity, Evidence, ReactionEvent
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.sources.output import OutputError, write_dataset
from lcbkg.sources.snapshot import SnapshotError, SourceConfig, build_manifest
from lcbkg.validate.dataset import Quarantined


@dataclasses.dataclass(frozen=True)
class SpeciesOutput:
    """One species file's records before the shared ones are taken out."""

    species: str
    entities: list[Entity]
    shared: list[Entity]
    assertions: list[Assertion]
    evidence: list[Evidence]
    events: list[ReactionEvent] = dataclasses.field(default_factory=list)
    quarantine: list[Quarantined] = dataclasses.field(default_factory=list)
    coverage: dict[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class SharedOutput:
    entities: list[Entity]
    assertions: list[Assertion]
    evidence: list[Evidence]
    coverage: dict[str, Any]


def partition_shared(outputs: list[SpeciesOutput]) -> tuple[list[SpeciesOutput], SharedOutput]:
    """Move records that are not one file's own into ``shared``, each exactly once.

    Shared entities: ``R-ALL`` ones and any entity id found in several files. Assertions
    about them (and any assertion id found in several files) are merged by id with the
    union of their evidence; evidence moves only when no record left in its file uses it.
    The alphabetically first file's copy wins; copies differing beyond their source pointer
    are counted.
    """
    ordered = sorted(outputs, key=lambda o: o.species)
    seen = Counter(e.entity_id for o in ordered for e in o.entities)
    multi = {i for i, n in seen.items() if n > 1}
    shared_ids = multi | {e.entity_id for o in ordered for e in o.shared}
    ids = Counter(a.assertion_id for o in ordered for a in o.assertions)
    conflicts: Counter[str] = Counter()

    def is_shared(a: Assertion) -> bool:
        return a.subject_id in shared_ids or ids[a.assertion_id] > 1

    entities: dict[str, Entity] = {}
    assertions: dict[str, Assertion] = {}
    for o in ordered:
        for e in [*o.shared, *(x for x in o.entities if x.entity_id in shared_ids)]:
            kept_entity = entities.setdefault(e.entity_id, e)
            if kept_entity is not e and _content(kept_entity) != _content(e):
                conflicts["entity"] += 1
        for a in filter(is_shared, o.assertions):
            first: Assertion = assertions.setdefault(a.assertion_id, a)
            if first is a:
                continue
            if _without_evidence(first) != _without_evidence(a):
                conflicts["assertion"] += 1
            merged = tuple(sorted({*first.evidence_ids, *a.evidence_ids}))
            assertions[a.assertion_id] = first.model_copy(update={"evidence_ids": merged})
    wanted = {i for a in assertions.values() for i in a.evidence_ids}
    evidence: dict[str, Evidence] = {}
    species: list[SpeciesOutput] = []
    for o in ordered:
        kept = [a for a in o.assertions if not is_shared(a)]
        used = {i for a in kept for i in a.evidence_ids} | {
            i for ev in o.events for i in ev.evidence_ids
        }
        moved = [ev for ev in o.evidence if ev.evidence_id in wanted - used]
        for ev in moved:
            evidence.setdefault(ev.evidence_id, ev)
        species.append(
            dataclasses.replace(
                o,
                entities=[e for e in o.entities if e.entity_id not in shared_ids],
                shared=[],
                assertions=kept,
                evidence=[ev for ev in o.evidence if ev not in moved],
            )
        )
    coverage = {
        "shared_entities": len(entities),
        "multi_file_entities": len(multi),
        "shared_assertions": len(assertions),
        "conflicting_copies": dict(sorted(conflicts.items())),
    }
    return species, SharedOutput(
        entities=sorted(entities.values(), key=lambda e: e.entity_id),
        assertions=sorted(assertions.values(), key=lambda a: a.assertion_id),
        evidence=sorted(evidence.values(), key=lambda e: e.evidence_id),
        coverage=coverage,
    )


def _content(e: Entity) -> dict[str, Any]:
    """An entity without its source pointers: copies read from different files differ there."""
    return {k: v for k, v in canonical_dict(e).items() if k != "sources"}


def _without_evidence(a: Assertion) -> dict[str, Any]:
    return {k: v for k, v in canonical_dict(a).items() if k != "evidence_ids"}


def normalize_reactome(config: SourceConfig, args: argparse.Namespace) -> int:
    """Normalize all species files; return 1 if anything was quarantined."""
    if not args.identity:
        raise SnapshotError("Reactome needs --identity (normalized UniProt datasets)")
    if not args.chemistry:
        raise SnapshotError("Reactome needs --chemistry (normalized ChEBI datasets)")
    output: Path = args.output
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise OutputError(f"refusing to write into existing non-empty path: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=output.parent, prefix=f".{output.name}.partial-"))
    try:
        code = _run(config, args, staging)
        if output.exists():
            output.rmdir()  # empty, checked above
        staging.rename(output)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return code


def _run(config: SourceConfig, args: argparse.Namespace, root: Path) -> int:
    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.contracts.vocab import EntityType
    from lcbkg.sources import reactome_events
    from lcbkg.sources.reactome import ADAPTER_VERSION, ReactomeSnapshot, normalize_entities
    from lcbkg.sources.reactome_biopax import open_member, parse_biopax, species_members
    from lcbkg.sources.signor_entities import Identity
    from lcbkg.sources.snapshot import read_verified_bytes
    from lcbkg.validate.prefixes import PrefixRegistry

    data = read_verified_bytes(config, args.raw_root)
    manifest = build_manifest(config, args.raw_root, ADAPTER_VERSION)
    snapshot = ReactomeSnapshot(config, manifest)
    proteins = Identity.load(args.identity)
    chemistry = Identity.load(args.chemistry, frozenset({EntityType.CHEMICAL_ENTITY}))
    predicates = PredicateRegistry.load(args.predicates)
    registry = PrefixRegistry.load()
    outputs: list[SpeciesOutput] = []
    for name in species_members(data):
        doc = parse_biopax(open_member(data, name))
        entities = normalize_entities(doc, name, snapshot, proteins=proteins, registry=registry)
        events = reactome_events.normalize_events(
            doc, name, entities, snapshot, chemistry=chemistry, predicates=predicates
        )
        outputs.append(
            SpeciesOutput(
                species=name.removesuffix(".owl").lower(),
                entities=list(entities.entities),
                shared=list(entities.shared),
                assertions=list(events.assertions),
                evidence=list(events.evidence),
                events=list(events.events),
                quarantine=[*entities.quarantine, *events.quarantine],
                coverage={
                    "snapshot": f"{manifest.resource}@{manifest.snapshot_id}",
                    "identity_datasets": list(proteins.sources),
                    "chemistry_datasets": list(chemistry.sources),
                    "entities": entities.coverage,
                    "events": events.coverage,
                },
            )
        )
        del doc
    species, shared = partition_shared(outputs)
    lines = []
    for o in species:
        write_dataset(
            root / o.species,
            {
                "entity": list(o.entities),
                "reaction_event": list(o.events),
                "assertion": list(o.assertions),
                "evidence": list(o.evidence),
            },
            o.quarantine,
            o.coverage,
        )
        lines.append(
            f"{o.species}: entities {len(o.entities)}  events {len(o.events)}  "
            f"membership {len(o.assertions)}  quarantined {len(o.quarantine)}"
        )
    write_dataset(
        root / "shared",
        {
            "entity": list(shared.entities),
            "assertion": list(shared.assertions),
            "evidence": list(shared.evidence),
            "source_manifest": [manifest],
        },
        [],
        {"snapshot": f"{manifest.resource}@{manifest.snapshot_id}", **shared.coverage},
    )
    lines.append(
        f"shared: entities {len(shared.entities)}  membership {len(shared.assertions)}  "
        f"conflicting copies {shared.coverage['conflicting_copies']} -> {args.output}"
    )
    sys.stdout.write("\n".join(lines) + "\n")
    return 1 if any(o.quarantine for o in species) else 0
