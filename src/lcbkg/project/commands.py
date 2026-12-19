"""``lcbkg project``: write a causal or reaction projection as GraphML (S3-01)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.project.export import causal_graph, reaction_graph
from lcbkg.project.graphml import render_graphml
from lcbkg.query.commands import DEFAULT_RELATION_REGISTRY, QueryError, _file_hashes, load_input
from lcbkg.query.context import ContextMode, ContextQuery


def add_project_parser(sub: Any) -> None:
    """Register ``project``."""
    project = sub.add_parser("project", help="Export a graph projection as GraphML.")
    project.add_argument("--kind", choices=("causal", "reaction"), required=True)
    project.add_argument("--input", type=Path, required=True, help="Dataset or store.")
    project.add_argument("--output", type=Path, required=True, help="GraphML file to write.")
    project.add_argument("--predicates", type=Path, default=DEFAULT_RELATION_REGISTRY)
    project.add_argument("--taxon")
    project.add_argument("--permissive", action="store_true", help="Causal: unknown context.")
    project.add_argument(
        "--include-unproven",
        action="store_true",
        help="Also export inferred and hypothesis claims and events.",
    )


def run_project(args: argparse.Namespace) -> int:
    """Write the projection; print a JSON summary; return an exit code."""
    try:
        dataset, origin = load_input(args.input)
        predicates = PredicateRegistry.load(args.predicates)
        if args.kind == "causal":
            policy = ProjectionPolicy(
                context=ContextQuery(
                    taxon_id=args.taxon,
                    mode=ContextMode.PERMISSIVE if args.permissive else ContextMode.STRICT,
                ),
                include_inferred=args.include_unproven,
                include_hypotheses=args.include_unproven,
            )
            graph = causal_graph(dataset, project_causal(dataset, predicates, policy))
            used = json.dumps(dataclasses.asdict(policy), sort_keys=True, default=list)
        else:
            if args.permissive:
                raise QueryError("--permissive applies to --kind causal only")
            graph = reaction_graph(
                dataset,
                capable_of=predicates.by_label("capable of").predicate_id,
                taxon_id=args.taxon,
                include_unproven=args.include_unproven,
            )
            used = json.dumps(
                {"taxon_id": args.taxon, "include_unproven": args.include_unproven},
                sort_keys=True,
            )
        graph.data.update(
            policy=used,
            input_source=origin["source"],
            input_files=json.dumps(_file_hashes(args.input), sort_keys=True),
        )
        args.output.write_text(render_graphml(graph), encoding="utf-8", newline="\n")
    except (QueryError, KeyError, OSError, ValueError) as exc:
        sys.stderr.write(f"projection failed: {exc}\n")
        return 2
    summary = {"output": str(args.output), "nodes": len(graph.nodes), "edges": len(graph.edges)}
    sys.stdout.write(json.dumps(summary, sort_keys=True) + "\n")
    return 0
