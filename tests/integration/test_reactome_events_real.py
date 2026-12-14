"""Opt-in: the first real Reactome 98 normalization (S2-04b).

Reads the datasets written on the workstation by
``lcbkg source normalize --config configs/sources/reactome.toml ...`` (commands in
docs/sources/reactome.md). Counts measured on 2026-12-14.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.integration]

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "data" / "normalized" / "reactome" / "98"
CHEBI = REPO / "data" / "normalized" / "chebi" / "258-reactome"


def _coverage(directory: Path) -> dict[str, Any]:
    path = directory / "coverage.json"
    if not path.is_file():
        pytest.skip(f"{directory} not normalized on this machine")
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_species_datasets_and_shared() -> None:
    _coverage(OUT / "shared")
    names = sorted(p.name for p in OUT.iterdir())
    assert len(names) == 16 and "shared" in names and "homo_sapiens" in names
    shared = _coverage(OUT / "shared")
    # 1,870 R-ALL entities plus 4 entities found in several species files (S2-04c fix)
    assert shared["shared_entities"] == 1874 and shared["multi_file_entities"] == 4
    assert shared["shared_assertions"] == 3515 and shared["conflicting_copies"] == {}
    assert not (OUT / "homo_sapiens" / "manifests.jsonl").exists()


def test_human_events() -> None:
    c = _coverage(OUT / "homo_sapiens")["events"]
    assert c["species_taxon"] == "NCBITaxon:9606"
    assert c["events"]["BiochemicalReaction"] == {
        "curated": 16159,
        "emitted": 12834,
        "quarantined": 3325,
    }
    assert c["events"]["Degradation"] == {"curated": 20, "emitted": 16, "quarantined": 4}
    assert c["event_types"] == {"biochemical_reaction": 11993, "transport": 857}
    assert c["quarantine_reasons"] == {"participant_unavailable": 3329}
    assert c["chemistry"]["unresolved"] == 0 and c["chemistry"]["primary"] == 21262
    assert c["membership_by_predicate"] == {
        "BFO:0000050": 16513,  # part of (pathways)
        "RO:0002180": 31939,  # has component
        "RO:0002351": 32432,  # has member
    }
    assert c["links_dropped"] == {
        "part_of:not_imported:TemplateReaction": 8,
        "part_of:reaction_quarantined": 3475,
    }
    assert c["controls_not_imported"] == {}  # every human control targets a curated event


def test_rodent_events() -> None:
    mouse = _coverage(OUT / "mus_musculus")["events"]
    rat = _coverage(OUT / "rattus_norvegicus")["events"]
    assert mouse["events"]["BiochemicalReaction"] == {
        "curated": 1339,
        "emitted": 1194,
        "quarantined": 145,
    }
    assert rat["events"]["BiochemicalReaction"] == {
        "curated": 307,
        "emitted": 270,
        "quarantined": 37,
    }
    assert (mouse["species_taxon"], rat["species_taxon"]) == ("NCBITaxon:10090", "NCBITaxon:10116")


def test_chebi_reseeded_with_reactome() -> None:
    c = _coverage(CHEBI)
    assert c["seed_sources"] == {"Reactome": 2035, "Rhea": 14389, "SIGNOR": 1315}
    assert c["terms"]["in_subset"] == 27574 and c["seeds"]["unresolved"] == []
