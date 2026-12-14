"""``lcbkg source normalize`` for Reactome: every species file of the pinned zip (S2-04b).

Writes ``<output>/<species>/`` (entities, reaction events, membership assertions,
evidence, quarantine, coverage) for each species file and ``<output>/shared/`` holding the
species-neutral ``R-ALL`` entities, merged across files: the source reference of the
alphabetically first file wins. The snapshot manifest is written once, in ``shared``; a
copy per species would collide at build (``duplicate_id``).
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from lcbkg.contracts import Entity
from lcbkg.sources.output import write_dataset
from lcbkg.sources.snapshot import SnapshotError, SourceConfig, build_manifest


def normalize_reactome(config: SourceConfig, args: argparse.Namespace) -> int:
    """Normalize all species files; return 1 if anything was quarantined."""
    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.contracts.vocab import EntityType
    from lcbkg.sources.reactome import ADAPTER_VERSION, ReactomeSnapshot, normalize_entities
    from lcbkg.sources.reactome_biopax import open_member, parse_biopax, species_members
    from lcbkg.sources.reactome_events import normalize_events
    from lcbkg.sources.signor_entities import Identity
    from lcbkg.sources.snapshot import read_verified_bytes
    from lcbkg.validate.prefixes import PrefixRegistry

    if not args.identity:
        raise SnapshotError("Reactome needs --identity (normalized UniProt datasets)")
    if not args.chemistry:
        raise SnapshotError("Reactome needs --chemistry (normalized ChEBI datasets)")
    data = read_verified_bytes(config, args.raw_root)
    manifest = build_manifest(config, args.raw_root, ADAPTER_VERSION)
    snapshot = ReactomeSnapshot(config, manifest)
    proteins = Identity.load(args.identity)
    chemistry = Identity.load(args.chemistry, frozenset({EntityType.CHEMICAL_ENTITY}))
    predicates = PredicateRegistry.load(args.predicates)
    registry = PrefixRegistry.load()
    shared: dict[str, Entity] = {}
    quarantined = False
    lines = []
    for name in species_members(data):
        doc = parse_biopax(open_member(data, name))
        entities = normalize_entities(doc, name, snapshot, proteins=proteins, registry=registry)
        events = normalize_events(
            doc, name, entities, snapshot, chemistry=chemistry, predicates=predicates
        )
        for entity in entities.shared:
            shared.setdefault(entity.entity_id, entity)
        species = name.removesuffix(".owl").lower()
        coverage: dict[str, Any] = {
            "snapshot": f"{manifest.resource}@{manifest.snapshot_id}",
            "identity_datasets": list(proteins.sources),
            "chemistry_datasets": list(chemistry.sources),
            "entities": entities.coverage,
            "events": events.coverage,
        }
        write_dataset(
            args.output / species,
            {
                "entity": list(entities.entities),
                "reaction_event": list(events.events),
                "assertion": list(events.assertions),
                "evidence": list(events.evidence),
            },
            [*entities.quarantine, *events.quarantine],
            coverage,
        )
        quarantined |= bool(entities.quarantine or events.quarantine)
        lines.append(
            f"{species}: entities {len(entities.entities)}  events {len(events.events)}  "
            f"membership {len(events.assertions)}  quarantined "
            f"{len(entities.quarantine) + len(events.quarantine)}"
        )
        del doc
    shared_entities: list[Entity] = sorted(shared.values(), key=lambda e: e.entity_id)
    write_dataset(
        args.output / "shared",
        {
            "entity": list(shared_entities),
            "source_manifest": [manifest],
        },
        [],
        {"snapshot": f"{manifest.resource}@{manifest.snapshot_id}", "shared_entities": len(shared)},
    )
    lines.append(f"shared: entities {len(shared)} -> {args.output}")
    sys.stdout.write("\n".join(lines) + "\n")
    return 1 if quarantined else 0
