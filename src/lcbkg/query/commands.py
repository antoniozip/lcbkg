"""``lcbkg query`` subcommands: entity lookup and signed causal paths (JSON output)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.project.causal import CausalProjection, ProjectionPolicy, project_causal
from lcbkg.query.context import ContextMode, ContextQuery
from lcbkg.query.evidence import TraceIndex, edge_trace, target_exclusions, taxon_flags
from lcbkg.query.hierarchy import (
    FIELD_ENTITY_TYPES,
    FOLLOWED_RELATION_LABELS,
    ContextHierarchy,
    HierarchyError,
)
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.paths import find_paths
from lcbkg.validate.dataset import Dataset

CONTEXT_OPTIONS = {
    "taxon": "taxon_id",
    "cell_type": "cell_type_id",
    "compartment": "compartment_id",
    "tissue": "tissue_id",
    "state": "biological_state_id",
    "intervention": "intervention_id",
}
EXPANDABLE_OPTIONS = sorted(o for o, f in CONTEXT_OPTIONS.items() if f in FIELD_ENTITY_TYPES)
#: Committed RO predicate registry of the source checkout (editable install).
DEFAULT_RELATION_REGISTRY = (
    Path(__file__).resolve().parents[3] / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
)


class QueryError(RuntimeError):
    """A query could not be answered (bad input, ambiguous or unknown term)."""


def add_query_parser(sub: Any) -> None:
    """Register ``query lookup``, ``paths``, ``reactions`` and ``pathways``."""
    query = sub.add_parser("query", help="Query a dataset directory or canonical store.")
    qsub = query.add_subparsers(dest="query_command", required=True)

    lookup = qsub.add_parser("lookup", help="Find entities by id, label or synonym.")
    lookup.add_argument("--input", type=Path, required=True)
    lookup.add_argument("--taxon", help="Restrict species-specific hits to this taxon.")
    lookup.add_argument("term")

    paths = qsub.add_parser("paths", help="Signed causal paths between two entities.")
    paths.add_argument("--input", type=Path, required=True)
    paths.add_argument("--predicates", type=Path, required=True, help="Predicate JSONL.")
    paths.add_argument("--source", required=True, help="Entity id or unambiguous label.")
    paths.add_argument("--target", required=True, help="Entity id or unambiguous label.")
    for option in CONTEXT_OPTIONS:
        paths.add_argument(f"--{option.replace('_', '-')}", dest=option)
    paths.add_argument("--permissive", action="store_true", help="Include unknown context.")
    paths.add_argument(
        "--expand",
        action="append",
        default=[],
        choices=EXPANDABLE_OPTIONS,
        help="Match descendants of this context option's value via --hierarchy (repeatable).",
    )
    paths.add_argument(
        "--hierarchy", type=Path, help="Dataset or store with ontology terms and axioms (GO)."
    )
    paths.add_argument(
        "--relation-registry",
        type=Path,
        default=DEFAULT_RELATION_REGISTRY,
        help="Resolved predicate registry used to identify followed relations by label.",
    )
    paths.add_argument("--direct-only", action="store_true")
    paths.add_argument("--include-inferred", action="store_true")
    paths.add_argument("--include-hypotheses", action="store_true")
    paths.add_argument("--max-length", type=int, default=4)
    paths.add_argument("--max-paths", type=int, default=100)
    paths.add_argument("--show-exclusions", action="store_true")
    paths.add_argument(
        "--evidence",
        action="store_true",
        help="Attach each edge's evidence trace (source record, publications, context, text).",
    )
    _add_reactions_parser(qsub)
    _add_pathways_parser(qsub)


def _add_reactions_parser(qsub: Any) -> None:
    from lcbkg.query.reactions import EXPANSIONS, SIDES

    reactions = qsub.add_parser(
        "reactions", help="Reactions involving a chemical, with catalysts (S2-03c)."
    )
    reactions.add_argument("--input", type=Path, required=True)
    reactions.add_argument("--chemical", required=True, help="Entity id or unambiguous label.")
    reactions.add_argument(
        "--expand", action="append", choices=EXPANSIONS, default=[], help="Opt-in expansion."
    )
    reactions.add_argument("--taxon", help="Keep only catalysts of this taxon.")
    reactions.add_argument(
        "--written-side",
        dest="side",
        choices=SIDES,
        default="any",
        help="Side of the written equation (Rhea L/R); not direction.",
    )
    reactions.add_argument("--predicates", type=Path, default=DEFAULT_RELATION_REGISTRY)
    reactions.add_argument("--max-reactions", type=int, default=200)


def _add_pathways_parser(qsub: Any) -> None:
    pathways = qsub.add_parser(
        "pathways", help="Curated pathways containing an entity's reactions (S2-04c)."
    )
    pathways.add_argument("--input", type=Path, required=True)
    pathways.add_argument("--entity", required=True, help="Entity id or unambiguous label.")
    pathways.add_argument("--taxon", help="Drop events and links curated for other species.")
    pathways.add_argument(
        "--expand", action="append", default=[], choices=["conjugates"],
        help="Chemicals only: also match ChEBI conjugate acid/base forms.",
    )  # fmt: skip
    pathways.add_argument("--predicates", type=Path, default=DEFAULT_RELATION_REGISTRY)
    pathways.add_argument("--max-reactions", type=int, default=200)


def _pathways(args: argparse.Namespace) -> dict[str, Any]:
    from lcbkg.query.pathways import PathwayQueryError, pathways_for

    dataset, origin = load_input(args.input)
    entity = _resolve(EntityIndex(dataset), args.entity, None)
    try:
        result = pathways_for(
            dataset,
            entity,
            predicates=PredicateRegistry.load(args.predicates),
            taxon_id=args.taxon,
            expand=frozenset(args.expand),
        )
    except (PathwayQueryError, KeyError) as exc:
        raise QueryError(str(exc)) from exc
    total = len(result["reactions"])
    result["reactions"] = result["reactions"][: args.max_reactions]
    result["truncated"] = total > args.max_reactions
    return {"input": origin, "files": _file_hashes(args.input), **result}


def _reactions(args: argparse.Namespace) -> dict[str, Any]:
    from lcbkg.query.reactions import ReactionQueryError, reactions_for

    dataset, origin = load_input(args.input)
    chemical = _resolve(EntityIndex(dataset), args.chemical, None)
    try:
        capable_of = PredicateRegistry.load(args.predicates).by_label("capable of").predicate_id
        result = reactions_for(
            dataset,
            chemical,
            expand=frozenset(args.expand),
            taxon_id=args.taxon,
            capable_of=capable_of,
            side=args.side,
        )
    except (ReactionQueryError, KeyError) as exc:
        raise QueryError(str(exc)) from exc
    total = len(result["reactions"])
    result["reactions"] = result["reactions"][: args.max_reactions]
    result["truncated"] = total > args.max_reactions
    return {"input": origin, "files": _file_hashes(args.input), **result}


def load_input(path: Path) -> tuple[Dataset, dict[str, Any]]:
    """Load a verified store, or validate a dataset directory and keep accepted records."""
    from lcbkg.store.canonical import MANIFEST_FILE, StoreIntegrityError, load_store
    from lcbkg.validate.checks import validate_dataset
    from lcbkg.validate.dataset import load_dataset
    from lcbkg.validate.prefixes import PrefixRegistry

    if not path.is_dir():
        raise QueryError(f"not a directory: {path}")
    if (path / MANIFEST_FILE).exists():
        try:
            return load_store(path), {"source": "store", "verified": True}
        except StoreIntegrityError as exc:
            raise QueryError(f"store verification failed: {exc}") from exc
    dataset, quarantine = load_dataset(path)
    report = validate_dataset(dataset, PrefixRegistry.load(), prior_quarantine=quarantine)
    return report.accepted, {"source": "dataset", "quarantined": len(report.quarantined)}


def _resolve(index: EntityIndex, term: str, taxon: str | None) -> str:
    result = index.lookup(term, taxon_id=taxon)
    if not result.hits:
        raise QueryError(f"no entity matches '{term}'")
    if result.ambiguous:
        options = ", ".join(f"{h.entity_id} ({h.entity_type}, {h.taxon_id})" for h in result.hits)
        raise QueryError(f"'{term}' is ambiguous; use an identifier: {options}")
    return result.hits[0].entity_id


def run_query(args: argparse.Namespace) -> int:
    """Execute a query subcommand; print JSON; return an exit code."""
    handlers = {
        "lookup": _lookup,
        "paths": _paths,
        "reactions": _reactions,
        "pathways": _pathways,
    }
    try:
        payload = handlers[args.query_command](args)
    except (QueryError, OSError, ValueError) as exc:
        sys.stderr.write(f"query failed: {exc}\n")
        return 2
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True, default=list) + "\n")
    return 0


def _lookup(args: argparse.Namespace) -> dict[str, Any]:
    dataset, origin = load_input(args.input)
    result = EntityIndex(dataset).lookup(args.term, taxon_id=args.taxon)
    return {
        "input": origin,
        "term": result.term,
        "ambiguous": result.ambiguous,
        "hits": [dataclasses.asdict(h) for h in result.hits],
    }


def _followed_relations(path: Path) -> dict[str, str]:
    """Identifiers of :data:`FOLLOWED_RELATION_LABELS` in a resolved predicate registry."""
    if not path.is_file():
        raise QueryError(f"relation registry not found: {path} (use --relation-registry)")
    registry = PredicateRegistry.load(path)
    found: dict[str, str] = {}
    for label in FOLLOWED_RELATION_LABELS:
        ids = [d.predicate_id for d in registry if d.label == label]
        if len(ids) != 1:
            raise QueryError(f"{path}: expected exactly one predicate labeled {label!r}: {ids}")
        found[label] = ids[0]
    return found


def _file_hashes(directory: Path) -> dict[str, str]:
    """SHA-256 of the record and manifest files read from a dataset or store directory."""
    from lcbkg.store.canonical import MANIFEST_FILE, file_checksum
    from lcbkg.validate.dataset import FILES

    names = sorted({*FILES.values(), MANIFEST_FILE})
    return {n: file_checksum(directory / n).sha256 for n in names if (directory / n).is_file()}


def _load_hierarchy(args: argparse.Namespace) -> tuple[ContextHierarchy | None, dict[str, Any]]:
    if not args.expand:
        if args.hierarchy is not None:
            raise QueryError("--hierarchy is only used with --expand")
        return None, {}
    if args.hierarchy is None:
        raise QueryError("--expand requires --hierarchy")
    from lcbkg.store.canonical import file_checksum

    relations = _followed_relations(args.relation_registry)
    dataset, origin = load_input(args.hierarchy)
    hierarchy = ContextHierarchy.from_dataset(dataset, frozenset(relations.values()))
    unused = hierarchy.summary()["unused_followed_relation_ids"]
    if unused:
        raise QueryError(
            f"followed relations {unused} match no axiom in {args.hierarchy}; the relation "
            "registry and the hierarchy source disagree on identifiers"
        )
    report = {
        "input": origin,
        "path": str(args.hierarchy),
        "files": _file_hashes(args.hierarchy),
        "relation_registry": {
            "path": str(args.relation_registry),
            "sha256": file_checksum(args.relation_registry).sha256,
        },
        "followed_relations": [{"label": k, "id": v} for k, v in relations.items()],
        **hierarchy.summary(),
    }
    return hierarchy, report


def _edge_payload(edge: Any, trace: TraceIndex, with_evidence: bool) -> dict[str, Any]:
    out = dataclasses.asdict(edge)
    out["query_flags"] = taxon_flags(edge, trace)
    if with_evidence:
        out["trace"] = edge_trace(edge, trace)
    return out


def _node_type(projection: CausalProjection, node: str) -> str | None:
    """Entity type value of a path node (None if the node has no loaded entity record)."""
    kind = projection.node_types.get(node)
    return kind.value if kind is not None else None


def _paths(args: argparse.Namespace) -> dict[str, Any]:
    dataset, origin = load_input(args.input)
    predicates = PredicateRegistry.load(args.predicates)
    try:
        context = ContextQuery(
            mode=ContextMode.PERMISSIVE if args.permissive else ContextMode.STRICT,
            expand=tuple(CONTEXT_OPTIONS[o] for o in dict.fromkeys(args.expand)),
            **{field: getattr(args, opt) for opt, field in CONTEXT_OPTIONS.items()},
        )
    except ValueError as exc:
        raise QueryError(str(exc)) from exc
    hierarchy, hierarchy_report = _load_hierarchy(args)
    index = EntityIndex(dataset)
    source = _resolve(index, args.source, context.taxon_id)
    target = _resolve(index, args.target, context.taxon_id)
    policy = ProjectionPolicy(
        context=context,
        direct_only=args.direct_only,
        include_inferred=args.include_inferred,
        include_hypotheses=args.include_hypotheses,
    )
    try:
        projection = project_causal(dataset, predicates, policy, hierarchy)
    except HierarchyError as exc:
        raise QueryError(str(exc)) from exc
    result = find_paths(
        projection, source, target, max_length=args.max_length, max_paths=args.max_paths
    )
    from lcbkg.store.canonical import file_checksum

    trace = TraceIndex(dataset)
    used = {a.predicate_id for a in dataset.of("assertion")}  # type: ignore[attr-defined]
    undefined = sorted(p for p in used if predicates.get(p) is None)
    payload: dict[str, Any] = {
        "input": origin,
        "policy": dataclasses.asdict(policy),
        "source": source,
        "target": target,
        "paths": [
            {
                "nodes": p.nodes,
                "labels": [trace.label(n) for n in p.nodes],
                "node_types": [_node_type(projection, n) for n in p.nodes],
                "assertion_ids": p.assertion_ids,
                "composed_sign": p.composed_sign,
                "disputed": p.disputed,
                "caveats": p.caveats,
                "flags": p.flags,
                "edges": [_edge_payload(e, trace, args.evidence) for e in p.edges],
            }
            for p in result.paths
        ],
        "excluded_into_target": target_exclusions(projection, trace, target),
        "truncated": result.truncated,
        "truncation_reason": result.truncation_reason,
        "search": {
            "expansions": result.expansions,
            "pruned_mixed_context": result.pruned_mixed_context,
            "pruned_family_intermediate": result.pruned_family_intermediate,
        },
        "predicate_registry": {
            "path": str(args.predicates),
            "sha256": file_checksum(args.predicates).sha256,
            "definitions": len(predicates),
        },
        "undefined_predicates": undefined,
        "context_hierarchy": hierarchy_report or None,
        "conflicts": [dataclasses.asdict(c) for c in projection.conflicts],
        "contests": [dataclasses.asdict(c) for c in projection.contests],
        "counts": {"included": len(projection.edges), "excluded": len(projection.exclusions)},
        "notes": projection.notes,
    }
    if args.show_exclusions:
        payload["exclusions"] = [dataclasses.asdict(x) for x in projection.exclusions]
    return payload
