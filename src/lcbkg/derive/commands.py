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
    review = dsub.add_parser(
        "apply-review",
        help="Write a curator review file into the phenotype mapping table (S2-02g).",
    )
    review.add_argument("--table", type=Path, default=DEFAULT_MAPPING)
    review.add_argument("--review", type=Path, required=True, help="review-<sha12>.json")
    review.add_argument("--signor", type=Path, required=True, help="Normalized SIGNOR dataset.")
    review.add_argument("--go", type=Path, required=True, help="Normalized GO dataset.")
    page = dsub.add_parser(
        "curation-page",
        help="Self-contained HTML page for reviewing the phenotype mapping table (S2-02g).",
    )
    page.add_argument("--table", type=Path, default=DEFAULT_MAPPING)
    page.add_argument("--phenotypes", type=Path, required=True, help="SIGNOR-PH.csv snapshot.")
    page.add_argument("--go-obo", type=Path, required=True, help="Pinned GO OBO file.")
    page.add_argument("--signor", type=Path, required=True, help="Normalized SIGNOR dataset.")
    page.add_argument("--go", type=Path, required=True, help="Normalized GO dataset.")
    page.add_argument("--identity", type=Path, action="append", required=True)
    page.add_argument("--predicates", type=Path, default=DEFAULT_PREDICATES)
    page.add_argument("--output", type=Path, required=True, help="HTML file to write.")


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


def _apply_review(args: argparse.Namespace) -> int:
    import datetime as dt
    import json
    import os
    from collections import Counter

    from lcbkg.derive.review import ReviewError, apply_review

    try:
        review = json.loads(args.review.read_text(encoding="utf-8"))
        if not isinstance(review, dict):
            raise ReviewError("review file must hold a JSON object")
        signor = _load_input(args.signor, "--signor")
        go = _load_input(args.go, "--go")
        data = apply_review(
            args.table.read_bytes(),
            review,
            signor,
            go,
            today=dt.date.today(),
            name=args.table.name,
        )
        staged = args.table.with_name(args.table.name + ".tmp")
        staged.write_bytes(data)
        os.replace(staged, args.table)
    except (ReviewError, OSError, ValueError) as exc:  # JSONDecodeError is a ValueError
        sys.stderr.write(f"apply-review failed: {type(exc).__name__}: {exc}\n")
        return 2
    verdicts = Counter(d.get("verdict") for d in review["decisions"].values())
    sys.stdout.write(
        f"applied: {sum(verdicts.values())} verdicts (accepted {verdicts['accept']}, "
        f"revised {verdicts['relation']}, flagged {verdicts['flag']}) -> {args.table}\n"
    )
    return 0


def _curation_page(args: argparse.Namespace) -> int:
    import datetime as dt
    import os

    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.derive import curation_page as cp
    from lcbkg.derive.phenotype_bridge import impact_counts
    from lcbkg.derive.phenotype_map import PhenotypeMapError, load_phenotype_map

    try:
        signor = _load_input(args.signor, "--signor")
        go = _load_input(args.go, "--go")
        identity = [_load_input(d, "--identity") for d in args.identity]
        table = load_phenotype_map(args.table, signor, go)
        registry = PredicateRegistry.load(args.predicates)
        rows = cp.page_rows(
            table,
            cp.read_descriptions(args.phenotypes),
            cp.read_definitions(args.go_obo),
            impact_counts(signor, go, table, registry, identity=identity),
        )
        html = cp.render_page(rows, table.sha256, dt.date.today().isoformat())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        staged = args.output.with_name(args.output.name + ".tmp")
        staged.write_text(html, encoding="utf-8")
        os.replace(staged, args.output)
    except (PhenotypeMapError, OSError, ValueError) as exc:
        sys.stderr.write(f"curation-page failed: {type(exc).__name__}: {exc}\n")
        return 2
    sys.stdout.write(f"page: {len(rows)} rows, table {table.sha256[:12]} -> {args.output}\n")
    return 0


def run_derive(args: argparse.Namespace) -> int:
    """Run a derive subcommand; 0 on success, 2 on bad inputs or output."""
    if args.derive_command == "apply-review":
        return _apply_review(args)
    if args.derive_command == "curation-page":
        return _curation_page(args)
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
