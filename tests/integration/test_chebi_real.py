"""Opt-in: the first real ChEBI 258 / Rhea 143 / SIGNOR normalization (S2-03b).

Reads the outputs written on the workstation (commands in docs/sources/chebi.md); counts
were measured on 2026-12-13 from the pinned snapshots and are recorded in the source docs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration]

REPO = Path(__file__).resolve().parents[2]
NORMALIZED = REPO / "data" / "normalized"
CHEBI = NORMALIZED / "chebi" / "258"
RHEA = NORMALIZED / "rhea" / "143"
SIGNOR = NORMALIZED / "signor" / "Oct2026-chebi258"
SIGNOR_BEFORE = NORMALIZED / "signor" / "Oct2026"
ATP, ATP4 = "CHEBI:15422", "CHEBI:30616"


def _coverage(directory: Path) -> dict:  # type: ignore[type-arg]
    path = directory / "coverage.json"
    if not path.is_file():
        pytest.skip(f"{directory} not normalized on this machine")
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _jsonl(path: Path) -> list[dict]:  # type: ignore[type-arg]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_chebi_subset_counts() -> None:
    c = _coverage(CHEBI)
    assert c["terms"] == {"input": 219229, "in_subset": 26685, "accepted": 26685, "quarantined": 0}
    assert c["seeds"] == {
        "input": 15402,
        "resolved_primary": 15391,
        "resolved_alt_id": 11,
        "unresolved": [],
    }
    assert c["seed_sources"] == {"Rhea": 14389, "SIGNOR": 1315}
    assert c["relations"] == {
        "is conjugate acid of": 6301,
        "is conjugate base of": 6301,
        "is_a": 44163,
    }
    assert c["alt_id_mappings"] == 12946
    manifests = _jsonl(CHEBI / "manifests.jsonl")
    assert [m["resource"] for m in manifests] == ["ChEBI"]


def test_atp_and_atp4_linked_by_conjugate_chain() -> None:
    _coverage(CHEBI)
    adjacency: dict[str, set[str]] = {}
    for r in _jsonl(CHEBI / "ontology_relations.jsonl"):
        if (r.get("relation_label") or "").startswith("is conjugate"):
            adjacency.setdefault(r["subject_id"], set()).add(r["object_id"])
    seen, todo = {ATP}, [ATP]
    while todo:
        for nxt in adjacency.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    assert ATP4 in seen  # SIGNOR's ATP reaches Rhea's ATP(4-), never merged with it
    entities = {e["entity_id"] for e in _jsonl(CHEBI / "entities.jsonl")}
    assert {ATP, ATP4} <= entities


def test_rhea_real_normalization() -> None:
    c = _coverage(RHEA)
    assert c["reactions"] == {
        "input": 19302,
        "accepted": 18612,
        "filtered_preliminary": 393,
        "filtered_obsolete": 297,
        "quarantined": 0,
    }
    assert c["chemistry"] == {
        "primary": 85011,
        "secondary": 5,
        "obsolete": 0,
        "ambiguous": 0,
        "unresolved": 0,
    }
    assert c["catalysis"] == {
        "input": 404521,
        "collapsed": 57587,
        "assertions": 35638,
        "filtered_protein_not_in_store": 343818,
        "filtered_reaction_not_imported": 3116,
        "quarantined": 0,
    }
    assert (c["compound_entities"], c["has_part_relations"]) == (2244, 2021)
    assert c["reactive_parts_unresolved"] == 0


def test_signor_creates_no_chebi_entities_and_keeps_its_rows() -> None:
    new, before = _coverage(SIGNOR), _coverage(SIGNOR_BEFORE)
    assert new["rows"] == before["rows"]  # no claim lost to ChEBI resolution
    assert new["assertions"] == before["assertions"] == 38091
    assert new["chemistry"]["unresolved_ids"] == []
    assert (new["chemistry"]["primary"], new["chemistry"]["secondary"]) == (1306, 9)
    assert not [e for e in _jsonl(SIGNOR / "entities.jsonl") if e["entity_id"].startswith("CHEBI:")]
    assert new["entities_by_type"]["chemical_entity"] == 244  # PubChem only
