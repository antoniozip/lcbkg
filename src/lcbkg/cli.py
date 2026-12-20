"""Command-line entry point.

Implemented: ``--version``, ``schema export``, ``validate``, ``build``, ``store verify``
``query lookup|paths`` and
``source fetch|verify|manifest``. ``project`` and ``model`` (AGENTS.md section 11) are added by
later tasks.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from lcbkg import __version__

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="lcbkg",
        description="Large Cellular Biology Knowledge Graph tooling (pre-alpha).",
    )
    parser.add_argument("--version", action="version", version=f"lcbkg {__version__}")
    sub = parser.add_subparsers(dest="command")

    schema = sub.add_parser("schema", help="Data contract utilities.")
    schema_sub = schema.add_subparsers(dest="schema_command", required=True)
    export = schema_sub.add_parser(
        "export", help="Generate JSON Schemas and the data dictionary from the models."
    )
    export.add_argument("--root", type=Path, default=Path.cwd(), help="Repository root.")
    export.add_argument(
        "--check", action="store_true", help="Fail if generated files are stale; write nothing."
    )

    validate = sub.add_parser(
        "validate", help="Validate a dataset directory of JSONL records (exit 1 if any rejected)."
    )
    validate.add_argument("--input", type=Path, required=True, help="Dataset directory.")
    validate.add_argument(
        "--release",
        action="store_true",
        help="Release mode: reject 'example:' identifiers and synthetic evidence.",
    )
    validate.add_argument("--shacl", action="store_true", help="Also run SHACL validation.")
    validate.add_argument(
        "--quarantine", type=Path, help="Write quarantined records as JSONL to this path."
    )

    build = sub.add_parser("build", help="Build a validated canonical store from a config.")
    build.add_argument("--config", type=Path, required=True, help="TOML file with [build].")
    build.add_argument("--output", type=Path, required=True, help="Store directory to write.")
    build.add_argument(
        "--require-release-ready",
        action="store_true",
        help="Exit 1 unless the manifest is release_ready.",
    )

    from lcbkg.derive.commands import add_derive_parser
    from lcbkg.project.commands import add_project_parser
    from lcbkg.query.commands import add_query_parser
    from lcbkg.sources.commands import add_predicates_parser, add_source_parser

    add_query_parser(sub)
    add_project_parser(sub)
    add_derive_parser(sub)
    add_source_parser(sub)
    add_predicates_parser(sub)

    store = sub.add_parser("store", help="Canonical store utilities.")
    store_sub = store.add_subparsers(dest="store_command", required=True)
    verify = store_sub.add_parser("verify", help="Verify store files against its manifest.")
    verify.add_argument("path", type=Path, help="Store directory.")
    return parser


def _build(args: argparse.Namespace) -> int:
    from lcbkg.store.build import BuildError, build, load_config

    try:
        config = load_config(args.config)
        manifest = build(config, args.output)
    except (BuildError, OSError, ValueError) as exc:  # ValueError covers config validation
        sys.stderr.write(f"build failed: {type(exc).__name__}: {exc}\n")
        return 2
    quarantined = sum(c.quarantined for c in manifest.counts)
    sys.stdout.write(
        f"content_hash: {manifest.content_hash}\n"
        f"accepted: {sum(c.accepted for c in manifest.counts)}  quarantined: {quarantined}\n"
        f"shacl_conforms: {manifest.shacl_conforms}  release_ready: {manifest.release_ready}\n"
    )
    if manifest.shacl_conforms is False:
        return 1
    if args.require_release_ready and not manifest.release_ready:
        return 1
    return 0


def _store_verify(path: Path) -> int:
    from lcbkg.store.canonical import StoreIntegrityError, verify_store

    try:
        manifest = verify_store(path)
    except (StoreIntegrityError, ValueError) as exc:
        sys.stderr.write(f"store verification failed: {exc}\n")
        return 1
    sys.stdout.write(f"ok: {len(manifest.outputs)} files, content_hash {manifest.content_hash}\n")
    return 0


def _validate(args: argparse.Namespace) -> int:
    import json

    from lcbkg.validate.checks import ValidationPolicy, validate_dataset
    from lcbkg.validate.dataset import load_dataset
    from lcbkg.validate.prefixes import PrefixRegistry

    if not args.input.is_dir():
        sys.stderr.write(f"not a directory: {args.input}\n")
        return 2
    registry = PrefixRegistry.load()
    dataset, quarantine = load_dataset(args.input)
    report = validate_dataset(
        dataset, registry, ValidationPolicy(release=args.release), prior_quarantine=quarantine
    )
    summary: dict[str, object] = {"prefix_registry": registry.version, **report.summary()}
    summary["warnings"] = report.warnings
    if args.shacl:
        from lcbkg.store.rdf import to_graph
        from lcbkg.validate.shacl import shacl_validate

        conforms, text = shacl_validate(to_graph(report.accepted, registry))
        summary["shacl_conforms"] = conforms
        if not conforms:
            sys.stderr.write(text)
    if args.quarantine:
        lines = (q.model_dump_json() + "\n" for q in report.quarantined)
        args.quarantine.write_text("".join(lines), encoding="utf-8")
    sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    failed = bool(report.quarantined) or summary.get("shacl_conforms") is False
    return 1 if failed else 0


def _schema_export(root: Path, check: bool) -> int:
    from lcbkg.contracts.export import export

    changed = export(root, check=check)
    for rel in changed:
        sys.stdout.write(f"{'stale' if check else 'wrote'}: {rel}\n")
    if check and changed:
        sys.stderr.write("generated contract files are stale; run `lcbkg schema export`\n")
        return 1
    if not changed:
        sys.stdout.write("generated contract files are up to date\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "schema" and args.schema_command == "export":
        return _schema_export(args.root, args.check)
    if args.command == "validate":
        return _validate(args)
    if args.command == "build":
        return _build(args)
    if args.command == "source":
        from lcbkg.sources.commands import run_source

        return run_source(args)
    if args.command == "predicates":
        from lcbkg.sources.commands import run_predicates

        return run_predicates(args)
    if args.command == "derive":
        from lcbkg.derive.commands import run_derive

        return run_derive(args)
    if args.command == "query":
        from lcbkg.query.commands import run_query

        return run_query(args)
    if args.command == "project":
        from lcbkg.project.commands import run_project

        return run_project(args)
    if args.command == "store" and args.store_command == "verify":
        return _store_verify(args.path)
    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
