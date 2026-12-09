"""``lcbkg source`` subcommands: fetch, verify and manifest for pinned snapshots."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from lcbkg.contracts.canonical import canonical_dict, canonical_json
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    fetch,
    load_source_config,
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
    ):
        command = ssub.add_parser(name, help=text)
        command.add_argument("--config", type=Path, required=True, help="Source TOML.")
        command.add_argument("--raw-root", type=Path, default=DEFAULT_RAW_ROOT)
        if name == "fetch":
            command.add_argument(
                "--allow-file-url", action="store_true", help="Testing only: accept file:// URLs."
            )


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
        else:
            manifest = build_manifest(config, args.raw_root, ADAPTER_VERSION)
            sys.stdout.write(canonical_json(canonical_dict(manifest)) + "\n")
    except (SnapshotError, OSError, ValueError) as exc:
        sys.stderr.write(f"source {args.source_command} failed: {exc}\n")
        return 2 if args.source_command == "fetch" else 1
    return 0
