"""Opt-in: run the GO adapter on the real pinned release (``-m integration``).

Pins the expected outcome of normalizing GO 2026-08-05 so any change in parsing or
normalization behaviour is noticed. Skipped when the snapshot is absent.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.sources.go import ADAPTER_VERSION, normalize_go
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    load_source_config,
    read_verified_text,
)
from lcbkg.validate.prefixes import PrefixRegistry

pytestmark = [pytest.mark.integration, pytest.mark.slow]

REPO = Path(__file__).resolve().parents[2]


def test_go_release_normalizes_as_pinned() -> None:
    config = load_source_config(REPO / "configs" / "sources" / "go.toml")
    raw = REPO / "data" / "raw"
    try:
        text = read_verified_text(config, raw)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip("GO snapshot not present")
        raise
    manifest = build_manifest(config, raw, ADAPTER_VERSION)
    result = normalize_go(text, config, PrefixRegistry.load(), manifest)
    coverage = result.coverage
    assert coverage["terms"] == {"input": 48340, "accepted": 48339, "quarantined": 1}
    assert [q.record_id for q in result.quarantine] == ["GO:0002391"]
    assert coverage["quarantine_reasons"] == {"invalid_identifier": 1}
    assert coverage["entities_by_type"] == {
        "biological_process": 30884,
        "cellular_component": 4600,
        "molecular_activity": 12855,
    }
    assert len(result.relations) == 73634
    assert len(result.mappings) == 3643
    assert coverage["typedefs_resolved"]["part_of"] == "BFO:0000050"
    assert coverage["typedefs_resolved"]["positively_regulates"] == "RO:0002213"
    ids = [e.entity_id for e in result.entities]
    assert len(ids) == len(set(ids))
