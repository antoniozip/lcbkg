"""CLI: ``lcbkg derive signor-phenotype-go`` (S2-02f, ADR 0011)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lcbkg.validate.dataset import Dataset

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


class DeriveInputError(ValueError):
    """An input dataset is missing or not clean enough to derive from."""


def _load_input(directory: Path, flag: str) -> Dataset:
    """Load a normalized dataset; refuse a missing one or one with quarantined records.

    A missing directory would otherwise load as an empty dataset and silently skip
    premises (review I-2).
    """
    from lcbkg.validate.dataset import load_dataset

    if not (directory / "entities.jsonl").is_file():
        raise DeriveInputError(f"{flag} {directory}: no entities.jsonl")
    dataset, quarantined = load_dataset(directory)
    if quarantined:
        raise DeriveInputError(f"{flag} {directory}: {len(quarantined)} quarantined records")
    return dataset


def run_derive(args: argparse.Namespace) -> int:
    """Run a derive subcommand; 0 on success, 2 on bad inputs or output."""
    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.derive.phenotype_bridge import derive_phenotype_bridge
    from lcbkg.derive.phenotype_map import PhenotypeMapError, load_phenotype_map
    from lcbkg.sources.output import OutputError, write_dataset

    try:
        signor = _load_input(args.signor, "--signor")
        go = _load_input(args.go, "--go")
        identity = [_load_input(d, "--identity") for d in args.identity]
        table = load_phenotype_map(args.mapping, signor, go)
        registry = PredicateRegistry.load(args.predicates)
        result = derive_phenotype_bridge(signor, go, table, registry, identity=identity)
        write_dataset(
            args.output,
            {"assertion": list(result.assertions), "mapping": list(result.mappings)},
            [],
            result.coverage,
        )
    except (PhenotypeMapError, OutputError, OSError, ValueError) as exc:
        sys.stderr.write(f"derive failed: {type(exc).__name__}: {exc}\n")
        return 2
    sys.stdout.write(
        f"derived: {len(result.assertions)}  mappings: {len(result.mappings)}  "
        f"skipped: {result.coverage['skipped']} -> {args.output}\n"
    )
    return 0
