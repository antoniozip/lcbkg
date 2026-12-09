"""Opt-in checks on the real pinned GO/RO snapshots (run with ``-m integration``).

Skipped when the snapshots are not present under ``data/raw`` (e.g. in CI).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from lcbkg.sources.obo import open_obo
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    load_source_config,
    verify_snapshot,
)

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"


@pytest.mark.parametrize(("name", "min_terms"), [("go.toml", 40000), ("ro.toml", 0)])
def test_pinned_snapshot_parses_cleanly(name: str, min_terms: int) -> None:
    config = load_source_config(REPO / "configs" / "sources" / name)
    try:
        path = verify_snapshot(config, RAW)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip(f"{config.resource} snapshot not present")
        raise
    kinds: Counter[str] = Counter()
    ids: Counter[str] = Counter()
    errors = 0
    with open_obo(path) as doc:
        assert doc.header_value("data-version") == config.data_version
        for stanza in doc.stanzas:
            kinds[stanza.kind] += 1
            errors += len(stanza.errors)
            ids[f"{stanza.kind}:{stanza.id}"] += 1
    assert errors == 0
    assert max(ids.values()) == 1  # identifiers unique per stanza kind
    assert kinds["Term"] >= min_terms
    assert kinds["Typedef"] > 0
    manifest = build_manifest(config, RAW, "snapshot/integration")
    assert manifest.files[0].sha256 == config.sha256
