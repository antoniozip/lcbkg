"""Command-line entry point.

Implemented: ``--version`` and ``schema export``. The other subcommands proposed in
AGENTS.md section 11 (validate, build, query, project, model) are added by later tasks.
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
    return parser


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
    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
