"""Opt-in: Reactome 98 entities from the pinned BioPAX zip (S2-04a).

Counts were measured on 2026-12-13 (docs/sources/reactome.md) against the UniProt
2026_04 human and rodent datasets. Only curated events are used; computationally
inferred events are counted and set aside.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lcbkg.sources.reactome import ReactomeSnapshot, normalize_entities
from lcbkg.sources.reactome_biopax import open_member, parse_biopax, species_members
from lcbkg.sources.signor_entities import Identity
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    load_source_config,
    read_verified_bytes,
)
from lcbkg.validate.prefixes import PrefixRegistry

pytestmark = [pytest.mark.integration]

REPO = Path(__file__).resolve().parents[2]
UNIPROT = [REPO / "data" / "normalized" / "uniprot" / f"{d}-2026_04" for d in ("human", "rodents")]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    config = load_source_config(REPO / "configs" / "sources" / "reactome.toml")
    try:
        data = read_verified_bytes(config, REPO / "data" / "raw")
    except SnapshotError:
        pytest.skip("pinned Reactome 98 snapshot not present")
    if not all((d / "entities.jsonl").is_file() for d in UNIPROT):
        pytest.skip("normalized UniProt datasets not present")
    snapshot = ReactomeSnapshot(config, build_manifest(config, REPO / "data" / "raw", "test"))
    identity = Identity.load(UNIPROT)
    out: dict[str, Any] = {"members": species_members(data)}
    for name in ("Homo_sapiens.owl", "Mus_musculus.owl", "Rattus_norvegicus.owl"):
        doc = parse_biopax(open_member(data, name))
        out[name] = normalize_entities(
            doc, name, snapshot, proteins=identity, registry=PrefixRegistry.load()
        ).coverage
    return out


def test_fifteen_species_files(run: dict[str, Any]) -> None:
    assert len(run["members"]) == 15 and "Homo_sapiens.owl" in run["members"]


def test_human(run: dict[str, Any]) -> None:
    c = run["Homo_sapiens.owl"]
    assert c["events"]["BiochemicalReaction"] == {"curated": 16159, "inferred": 0}
    assert c["events"]["Pathway"] == {"curated": 2889, "inferred": 0}
    assert c["entities_by_type"] == {
        "biological_process": 2889,
        "chemical_entity": 7,
        "gene": 1603,
        "protein_complex": 15003,
        "protein_family": 3525,
        "proteoform": 30266,
        "rna": 748,
    }
    assert (c["shared_entities"], c["chebi_referenced"]) == (1866, 3802)
    assert c["quarantine_reasons"] == {
        "complex_blocked": 2296,
        "complex_taxon_undetermined": 311,
        "family_taxon_undetermined": 13,
        "mixed_entity_set": 236,
        "set_blocked": 306,
        "taxon_unknown": 125,
        "unsupported_physical_entity": 1236,
    }
    assert c["uniprot"]["primary"] == 29123 and c["uniprot"]["unresolved"] == 35
    assert c["uniprot"]["not_attempted"] == 1108  # pathogen proteins in human events


def test_mouse_and_rat_curated_only(run: dict[str, Any]) -> None:
    mouse, rat = run["Mus_musculus.owl"], run["Rattus_norvegicus.owl"]
    assert mouse["events"]["BiochemicalReaction"] == {"curated": 1339, "inferred": 8916}
    assert rat["events"]["BiochemicalReaction"] == {"curated": 307, "inferred": 8677}
    assert mouse["events"]["Pathway"]["curated"] == 0  # every mouse pathway is inferred
    assert mouse["entities_by_type"]["proteoform"] == 2526
    assert rat["entities_by_type"]["proteoform"] == 476
    assert (mouse["uniprot"]["unresolved"], rat["uniprot"]["unresolved"]) == (70, 52)
