"""Prefix registry: CURIE validation, expansion and contraction (ADR 0002).

Sources: a pinned Bioregistry extract (``ontologies/prefixes/bioregistry_subset.json``)
plus project-local prefixes (``ontologies/prefixes/local_prefixes.json``). CURIEs must use
the registry's preferred prefix exactly; synonyms and case variants are reported, not
silently rewritten (normalization is an adapter responsibility). A malformed upstream
local-id pattern may be replaced by a reviewed ``pattern_overrides`` entry in the local
file; it is bound to the exact upstream pattern it replaces.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_IRI_UNSAFE = re.compile(r'[\s<>"{}|\\^`]')

#: Default location of the registry files in a source checkout.
DEFAULT_DIR = Path(__file__).resolve().parents[3] / "ontologies" / "prefixes"


@dataclass(frozen=True)
class PrefixInfo:
    """One registered prefix."""

    prefix: str
    uri_prefix: str
    pattern: str | None
    synonyms: tuple[str, ...]
    release_allowed: bool
    origin: str


@dataclass(frozen=True)
class CurieIssue:
    """A CURIE problem with a stable reason code."""

    code: str
    curie: str
    message: str


def _pattern_overrides(
    bio_rows: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> dict[str, str]:
    """Validated local replacements of malformed upstream local-id patterns.

    Each override names a pinned Bioregistry prefix, the exact upstream pattern it
    replaces (so a registry update fails loudly instead of being silently masked), a
    compilable replacement and a reason.

    Raises:
        ValueError: on an unknown prefix, a stale ``upstream_pattern``, a duplicate,
            a missing reason or an invalid regular expression.
    """
    upstream = {row["prefix"]: row["pattern"] for row in bio_rows}
    out: dict[str, str] = {}
    for row in rows:
        prefix = row["prefix"]
        if prefix not in upstream:
            raise ValueError(f"pattern override for unregistered prefix {prefix!r}")
        if row["upstream_pattern"] != upstream[prefix]:
            raise ValueError(f"pattern override for {prefix!r} is stale: upstream pattern changed")
        if prefix in out or not str(row.get("reason", "")).strip():
            raise ValueError(f"pattern override for {prefix!r} is duplicated or lacks a reason")
        re.compile(row["pattern"])
        out[prefix] = row["pattern"]
    return out


class PrefixRegistry:
    """Immutable lookup of registered prefixes."""

    def __init__(self, entries: list[PrefixInfo], *, version: str) -> None:
        self.version = version
        self._by_prefix = {e.prefix: e for e in entries}
        if len(self._by_prefix) != len(entries):
            raise ValueError("duplicate prefix in registry")
        uris = sorted(e.uri_prefix for e in entries)
        if len(set(uris)) != len(uris):
            raise ValueError("duplicate uri_prefix in registry")
        for shorter, longer in itertools.pairwise(uris):
            if longer.startswith(shorter):
                raise ValueError(f"nested uri_prefix makes contraction ambiguous: {longer}")
        self._aliases: dict[str, str] = {}  # case-insensitive, for check() suggestions only
        self._exact_aliases: dict[str, str] = {}  # exact-case synonyms, used by normalize()
        for entry in entries:
            for alias in (entry.prefix, *entry.synonyms):
                self._aliases.setdefault(alias.lower(), entry.prefix)
                owner = self._exact_aliases.setdefault(alias, entry.prefix)
                if owner != entry.prefix:
                    raise ValueError(
                        f"prefix synonym {alias!r} claimed by {owner} and {entry.prefix}"
                    )
        # Longest URI prefix first so contraction picks the most specific namespace.
        self._by_uri = sorted(entries, key=lambda e: len(e.uri_prefix), reverse=True)

    @classmethod
    def load(cls, directory: Path = DEFAULT_DIR) -> PrefixRegistry:
        """Load the Bioregistry subset and local prefixes from ``directory``."""
        try:
            bio = json.loads((directory / "bioregistry_subset.json").read_text("utf-8"))
            local = json.loads((directory / "local_prefixes.json").read_text("utf-8"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"prefix registry files not found in {directory}") from exc
        overrides = _pattern_overrides(bio["prefixes"], local.get("pattern_overrides", []))
        entries = [
            PrefixInfo(
                prefix=row["prefix"],
                uri_prefix=row["uri_prefix"],
                pattern=overrides.get(row["prefix"], row["pattern"]),
                synonyms=tuple(row["synonyms"]),
                release_allowed=True,
                origin="bioregistry",
            )
            for row in bio["prefixes"]
        ]
        entries += [
            PrefixInfo(
                prefix=row["prefix"],
                uri_prefix=row["uri_prefix"],
                pattern=row["pattern"],
                synonyms=(),
                release_allowed=row["release_allowed"],
                origin="local",
            )
            for row in local["prefixes"]
        ]
        return cls(entries, version=f"bioregistry-{bio['bioregistry_version']}+local")

    def get(self, prefix: str) -> PrefixInfo | None:
        """Return the entry for an exact preferred prefix."""
        return self._by_prefix.get(prefix)

    def check(self, curie: str, *, release: bool = False) -> CurieIssue | None:
        """Validate a CURIE; return ``None`` if acceptable."""
        prefix, sep, local_id = curie.partition(":")
        if not sep:
            return CurieIssue("curie_malformed", curie, "missing ':'")
        if not local_id or _IRI_UNSAFE.search(local_id):
            return CurieIssue("curie_malformed", curie, "empty or IRI-unsafe local id")
        entry = self._by_prefix.get(prefix)
        if entry is None:
            canonical = self._aliases.get(prefix.lower())
            if canonical is not None:
                msg = f"prefix '{prefix}' is not the preferred form; use '{canonical}'"
                return CurieIssue("noncanonical_prefix", curie, msg)
            return CurieIssue("unknown_prefix", curie, f"prefix '{prefix}' is not registered")
        # ASCII: ``\d`` must not accept non-ASCII digits in identifiers.
        if entry.pattern and re.fullmatch(entry.pattern, local_id, flags=re.ASCII) is None:
            msg = f"local id '{local_id}' does not match {entry.pattern}"
            return CurieIssue("local_id_pattern_mismatch", curie, msg)
        if release and not entry.release_allowed:
            msg = f"prefix '{prefix}' is not allowed in releases"
            return CurieIssue("prefix_not_releasable", curie, msg)
        return None

    def normalize(self, curie: str) -> str | None:
        """Rewrite a CURIE to its preferred prefix (synonym/case variants) if valid.

        Accepted rewrites: exact-case registered synonyms (e.g. ``RHEA`` -> ``rhea``) and
        case variants of a preferred prefix. Returns ``None`` if the prefix is
        unregistered, project-local (``lcbkg``, ``example``) or the local id is invalid.
        For adapters only: validation itself never rewrites identifiers.
        """
        prefix, sep, local_id = curie.partition(":")
        if not sep:
            return None
        canonical = self._exact_aliases.get(prefix)
        if canonical is None:  # case variants only of the preferred prefix itself
            canonical = next((p for p in self._by_prefix if p.lower() == prefix.lower()), None)
        if canonical is None or self._by_prefix[canonical].origin == "local":
            return None
        candidate = f"{canonical}:{local_id}"
        return candidate if self.check(candidate) is None else None

    def expand(self, curie: str) -> str:
        """Expand a CURIE with a registered preferred prefix to an IRI."""
        prefix, _, local_id = curie.partition(":")
        entry = self._by_prefix.get(prefix)
        if entry is None:
            raise KeyError(f"unregistered prefix: {prefix}")
        return entry.uri_prefix + local_id

    def contract(self, iri: str) -> str:
        """Contract an IRI to a CURIE using the most specific URI prefix."""
        for entry in self._by_uri:
            if iri.startswith(entry.uri_prefix):
                return f"{entry.prefix}:{iri[len(entry.uri_prefix) :]}"
        raise KeyError(f"no registered URI prefix for {iri}")
