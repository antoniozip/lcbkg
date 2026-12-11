"""CLI: ``lcbkg derive signor-phenotype-go`` (S2-02f, ADR 0011)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

DEFAULT_MAPPING = Path("ontologies/mappings/signor_phenotype_go.tsv")
DEFAULT_PREDICATES = Path("ontologies/predicates/lcbkg_predicates.jsonl")


def add_derive_parser(sub: Any) -> None:
    """Register ``derive signor-phenotype-go``."""
    derive = sub.add_parser("derive", help="Build derived datasets by documented rules.")
    dsub = derive.add_subparsers(dest="derive_command", required=True)
    bridge = dsub.add_parser(
        "signor-phenotype-go",
        help="Inferred bridge claims from SIGNOR phenotypes to GO processes (ADR 0011).",
    )
    bridge.add_argument("--signor", type=Path, required=True, help="Normalized SIGNOR dataset.")
    bridge.add_argument("--go", type=Path, required=True, help="Normalized GO dataset.")
    bridge.add_argument(
        "--identity",
        type=Path,
        action="append",
        required=True,
        help="Protein identity datasets SIGNOR was normalized against (repeatable).",
    )
    bridge.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    bridge.add_argument("--predicates", type=Path, default=DEFAULT_PREDICATES)
    bridge.add_argument("--output", type=Path, required=True)


def run_derive(args: argparse.Namespace) -> int:
    """Run a derive subcommand; 0 on success."""
    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.derive.phenotype_bridge import derive_phenotype_bridge
    from lcbkg.derive.phenotype_map import load_phenotype_map
    from lcbkg.sources.output import write_dataset
    from lcbkg.validate.dataset import load_dataset

    signor, _ = load_dataset(args.signor)
    go, _ = load_dataset(args.go)
    identity = [load_dataset(d)[0] for d in args.identity]
    table = load_phenotype_map(args.mapping, signor, go)
    registry = PredicateRegistry.load(args.predicates)
    result = derive_phenotype_bridge(signor, go, table, registry, identity=identity)
    write_dataset(
        args.output,
        {"assertion": list(result.assertions), "mapping": list(result.mappings)},
        [],
        result.coverage,
    )
    sys.stdout.write(
        f"derived: {len(result.assertions)}  mappings: {len(result.mappings)}  "
        f"skipped: {result.coverage['skipped']} -> {args.output}\n"
    )
    return 0
