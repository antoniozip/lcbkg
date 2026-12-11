"""Opt-in checks of the RO catalog and the resolved predicate registry on the real pinned
RO snapshot (run with ``-m integration``); skipped when the snapshot is absent."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import PredicateFamily
from lcbkg.sources.predicates import load_spec, render_registry, resolve_predicates
from lcbkg.sources.ro import ADAPTER_VERSION, RelationCatalog, build_relation_catalog
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    load_source_config,
    read_verified_text,
)
from lcbkg.validate.prefixes import PrefixRegistry

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
PREDICATES = REPO / "ontologies" / "predicates"


@pytest.fixture(scope="module")
def ro():  # type: ignore[no-untyped-def]
    config = load_source_config(REPO / "configs" / "sources" / "ro.toml")
    try:
        text = read_verified_text(config, RAW)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip("RO snapshot not present")
        raise
    return config, build_relation_catalog(text, config)


def test_real_ro_catalog_accounting(ro) -> None:  # type: ignore[no-untyped-def]
    _, result = ro
    assert result.coverage["typedefs"] == {
        "input": 711,
        "accepted": 711,
        "quarantined": 0,
        "obsolete": 17,
    }
    assert result.quarantine == []
    # Axiom annotations (IAO editor notes, 'comment') on def/domain/range are counted only.
    assert result.coverage["axiom_annotations_not_imported"] == {"def": 3, "domain": 3, "range": 2}
    assert result.coverage["ambiguous_labels"] == {}
    assert result.coverage["not_imported_stanzas"] == {"Term": 54}


def test_committed_registry_matches_pinned_ro(ro) -> None:  # type: ignore[no-untyped-def]
    config, result = ro
    spec = load_spec(PREDICATES / "lcbkg_predicates.spec.toml")
    definitions = resolve_predicates(spec, RelationCatalog(result.relations), PrefixRegistry.load())
    files = render_registry(definitions, build_manifest(config, RAW, ADAPTER_VERSION))
    for name, text in files.items():
        assert (PREDICATES / name).read_text("utf-8") == text, f"{name} is stale"


def test_registry_semantics() -> None:
    registry = PredicateRegistry.load(PREDICATES / "lcbkg_predicates.jsonl")
    definitions = list(registry)
    families = Counter(d.family for d in definitions)
    # S2-02c added "regulates activity of", "regulates quantity of", "causally influences".
    assert families[PredicateFamily.CAUSAL] == 19
    assert len(definitions) == 37
    assert all(d.definition_source and d.definition_source.source_name == "RO" for d in definitions)
    # Non-causal relations never carry a sign or implied qualifiers.
    for d in definitions:
        if d.family is not PredicateFamily.CAUSAL:
            assert d.causal_sign is None and d.implied_directness is None
