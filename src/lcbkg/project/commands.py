"""``lcbkg project``: write a projection as GraphML (S3-01, S3-02)."""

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
from lcbkg.project.regulatory import regulatory_graph
from lcbkg.query.commands import DEFAULT_RELATION_REGISTRY, QueryError, _file_hashes, load_input
from lcbkg.query.context import ContextMode, ContextQuery


def add_project_parser(sub: Any) -> None:
    """Register ``project``."""
    project = sub.add_parser("project", help="Export a graph projection as GraphML.")
    project.add_argument("--kind", choices=("causal", "reaction", "regulatory"), required=True)
    project.add_argument("--input", type=Path, required=True, help="Dataset or store.")
    project.add_argument("--output", type=Path, required=True, help="GraphML file to write.")
    project.add_argument("--predicates", type=Path, default=DEFAULT_RELATION_REGISTRY)
    project.add_argument("--taxon")
    project.add_argument(
        "--permissive", action="store_true", help="Causal, regulatory: unknown context."
    )
    project.add_argument(
        "--include-unproven",
        action="store_true",
        help="Also export inferred and hypothesis claims and events.",
    )
    project.add_argument(
        "--assume-activity",
        action="store_true",
        help="Regulatory: link an entity's activity to its outgoing claims (an assumption).",
    )


def run_project(args: argparse.Namespace) -> int:
    """Write the projection; print a JSON summary; return an exit code."""
    try:
        if args.assume_activity and args.kind != "regulatory":
            raise QueryError("--assume-activity applies to --kind regulatory only")
        dataset, origin = load_input(args.input)
        predicates = PredicateRegistry.load(args.predicates)
        if args.kind != "reaction":
            policy = ProjectionPolicy(
                context=ContextQuery(
                    taxon_id=args.taxon,
                    mode=ContextMode.PERMISSIVE if args.permissive else ContextMode.STRICT,
                ),
                include_inferred=args.include_unproven,
                include_hypotheses=args.include_unproven,
            )
            projection = project_causal(dataset, predicates, policy)
            options = dataclasses.asdict(policy)
            if args.kind == "causal":
                graph = causal_graph(dataset, projection)
            else:
                graph = regulatory_graph(dataset, projection, assume_activity=args.assume_activity)
                options["assume_activity"] = args.assume_activity
            used = json.dumps(options, sort_keys=True, default=list)
        else:
            if args.permissive:
                raise QueryError("--permissive applies to --kind causal and regulatory only")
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
