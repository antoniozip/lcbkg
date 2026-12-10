"""``lcbkg source`` subcommands: fetch, verify and manifest for pinned snapshots."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from lcbkg.contracts.canonical import canonical_dict, canonical_json
from lcbkg.sources.output import OutputError, write_dataset
from lcbkg.sources.snapshot import (
    SnapshotError,
    SourceConfig,
    build_manifest,
    fetch,
    load_source_config,
    read_verified_text,
    verify_snapshot,
)

ADAPTER_VERSION = "snapshot/0.1.0"
DEFAULT_RAW_ROOT = Path("data/raw")


def add_source_parser(sub: Any) -> None:
    """Register ``source fetch|verify|manifest``."""
    source = sub.add_parser("source", help="Pinned source snapshots.")
    ssub = source.add_subparsers(dest="source_command", required=True)
    for name, text in (
        ("fetch", "Download the pinned release if absent (network), then verify."),
        ("verify", "Verify a local snapshot against its pin (offline)."),
        ("manifest", "Print the SourceManifest record of a verified snapshot (offline)."),
        ("normalize", "Normalize a verified snapshot into a dataset directory (offline)."),
    ):
        command = ssub.add_parser(name, help=text)
        command.add_argument("--config", type=Path, required=True, help="Source TOML.")
        command.add_argument("--raw-root", type=Path, default=DEFAULT_RAW_ROOT)
        if name == "normalize":
            command.add_argument("--output", type=Path, required=True, help="New directory.")
        if name == "fetch":
            command.add_argument(
                "--allow-file-url", action="store_true", help="Testing only: accept file:// URLs."
            )


def _normalize(config: SourceConfig, raw_root: Path, output: Path) -> int:
    from lcbkg.sources.go import ADAPTER_VERSION as GO_ADAPTER
    from lcbkg.sources.go import normalize_go
    from lcbkg.validate.prefixes import PrefixRegistry

    if config.resource != "GO":
        raise SnapshotError(f"no normalizer for resource {config.resource!r} yet")
    text = read_verified_text(config, raw_root)
    manifest = build_manifest(config, raw_root, GO_ADAPTER)
    result = normalize_go(text, config, PrefixRegistry.load(), manifest)
    write_dataset(
        output,
        {
            "entity": list(result.entities),
            "ontology_relation": list(result.relations),
            "mapping": list(result.mappings),
            "source_manifest": [manifest],
        },
        result.quarantine,
        result.coverage,
    )
    terms = result.coverage["terms"]
    sys.stdout.write(
        f"terms: {terms['input']}  accepted: {terms['accepted']}  "
        f"quarantined: {terms['quarantined']}  relations: {len(result.relations)}  "
        f"alt_id mappings: {len(result.mappings)} -> {output}\n"
    )
    return 1 if result.quarantine else 0


def run_source(args: argparse.Namespace) -> int:
    """Execute a source subcommand; return an exit code."""
    try:
        config = load_source_config(args.config)
        if args.source_command == "fetch":
            path = fetch(config, args.raw_root, allow_file_url=args.allow_file_url)
            sys.stdout.write(f"ok: {path}\n")
        elif args.source_command == "verify":
            path = verify_snapshot(config, args.raw_root)
            sys.stdout.write(f"ok: {path}\n")
        elif args.source_command == "manifest":
            manifest = build_manifest(config, args.raw_root, ADAPTER_VERSION)
            sys.stdout.write(canonical_json(canonical_dict(manifest)) + "\n")
        else:
            return _normalize(config, args.raw_root, args.output)
    except (SnapshotError, OutputError, OSError, ValueError) as exc:
        sys.stderr.write(f"source {args.source_command} failed: {exc}\n")
        return 2 if args.source_command == "fetch" else 1
    return 0
