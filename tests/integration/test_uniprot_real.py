"""Opt-in: protein identity from the pinned UniProtKB/Swiss-Prot 2026_04 divisions (S2-02b).

Pins the adapter's accounting on the real human and rodent division files, checks that
the normalized records pass build validation unchanged, and measures how SIGNOR's
protein identifiers resolve against them. Proteins are addressed by their exact UniProt
recommended names or by SIGNOR's own complex membership, never by accessions written by
hand. Skipped when the snapshots are absent. Slow (several minutes).
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from pathlib import Path

import pytest

from lcbkg.contracts import Entity
from lcbkg.contracts.vocab import EntityType, MappingMethod, MappingRelation
from lcbkg.sources.output import write_dataset
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    iter_verified_lines,
    load_source_config,
    read_verified_text,
)
from lcbkg.sources.uniprot import ADAPTER_VERSION, UniProtResult, normalize_uniprot
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

pytestmark = [pytest.mark.integration, pytest.mark.slow]

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
DIVISIONS = ("human", "rodents")
#: Secondary-accession claims quarantined when both divisions are validated together.
EXPECTED_AMBIGUOUS_CLAIMS = 2679  # 794 + 1250 within-file, the rest across divisions


@pytest.fixture(scope="module")
def normalized() -> dict[str, tuple[UniProtResult, object]]:
    registry = PrefixRegistry.load()
    out = {}
    for division in DIVISIONS:
        config = load_source_config(REPO / "configs" / "sources" / f"uniprot_sprot_{division}.toml")
        try:
            manifest = build_manifest(config, RAW, ADAPTER_VERSION)
        except SnapshotError as exc:
            if "not found" in str(exc):
                pytest.skip(f"{config.resource} snapshot not present")
            raise
        lines = iter_verified_lines(config, RAW)
        out[division] = (normalize_uniprot(lines, config, registry, manifest), manifest)
    return out


@pytest.fixture(scope="module")
def entities(normalized: dict[str, tuple[UniProtResult, object]]) -> dict[str, Entity]:
    return {e.entity_id: e for res, _ in normalized.values() for e in res.entities}


def _secondary(res: UniProtResult) -> set[str]:
    return {str(m.object_id) for m in res.mappings if m.method is MappingMethod.SOURCE_SECONDARY_ID}


@pytest.mark.parametrize(
    ("division", "expected"),
    [
        (
            "human",
            {
                "entries": {"input": 20429, "accepted": 20429, "quarantined": 0},
                "entities_by_type": {"protein": 20429, "protein_isoform": 32865},
                "isoform_ids": {
                    "created": 32865,
                    "entry_secondary_accession": 105,
                    "other_entry_accession": 240,
                },
                "secondary_accessions": {
                    "mapped": 70628,
                    "ambiguous_within_file_quarantined_at_build": {"is_primary": 0, "shared": 794},
                },
                "quarantine_reasons": {},
                "gene_xref_kept": {"NCBIGene": 19313, "hgnc": 20380},
                "distinct_taxa": 1,
                "dropped_values": [],
            },
        ),
        (
            "rodents",
            {
                "entries": {"input": 27286, "accepted": 27286, "quarantined": 0},
                "entities_by_type": {"protein": 27286, "protein_isoform": 16401},
                "isoform_ids": {
                    "created": 16401,
                    "entry_secondary_accession": 102,
                    "other_entry_accession": 186,
                },
                "secondary_accessions": {
                    "mapped": 36711,
                    "ambiguous_within_file_quarantined_at_build": {"is_primary": 0, "shared": 1250},
                },
                "quarantine_reasons": {},
                "gene_xref_kept": {"MGI": 17199, "NCBIGene": 24510, "rgd": 8173},
                "distinct_taxa": 570,
                "dropped_values": [],
            },
        ),
    ],
)
def test_accounting(
    normalized: dict[str, tuple[UniProtResult, object]], division: str, expected: dict[str, object]
) -> None:
    coverage = normalized[division][0].coverage
    assert {key: coverage[key] for key in expected} == expected


def test_rodent_division_taxa(normalized: dict[str, tuple[UniProtResult, object]]) -> None:
    top = normalized["rodents"][0].coverage["proteins_by_taxon_top"]
    assert (top["NCBITaxon:10090"], top["NCBITaxon:10116"]) == (17285, 8239)
    human = normalized["human"][0]
    assert {e.taxon_id for e in human.entities} == {"NCBITaxon:9606"}


def test_combined_divisions_pass_build_validation_except_cross_species_secondaries(
    normalized: dict[str, tuple[UniProtResult, object]], tmp_path: Path
) -> None:
    """Human + rodent records validated together, as `lcbkg build` would see them.

    The only quarantine is cross-division secondary accessions (demerged across species):
    each is claimed by one human and one rodent entry, so every claim is quarantined
    (``secondary_id_shared``) instead of becoming an exact cross-species route.
    """
    out = tmp_path / "combined"
    results = [res for res, _ in normalized.values()]
    write_dataset(
        out,
        {
            "entity": [e for res in results for e in res.entities],
            "mapping": [m for res in results for m in res.mappings],
            "source_manifest": [manifest for _, manifest in normalized.values()],
        },
        [q for res in results for q in res.quarantine],
        {},
    )
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, PrefixRegistry.load(), prior_quarantine=quarantine)
    new = report.quarantined[len(quarantine) :]
    codes = Counter(code for q in new for code in q.reason_codes)
    print("combined validation quarantine:", dict(codes))
    claimants: dict[str, set[str]] = {}
    for res in results:
        for m in res.mappings:
            if m.method is MappingMethod.SOURCE_SECONDARY_ID:
                claimants.setdefault(str(m.object_id), set()).add(m.subject_id)
    ambiguous = {s for s, owners in claimants.items() if len(owners) > 1}
    expected = sum(len(claimants[s]) for s in ambiguous)
    assert codes == {"secondary_id_shared": expected}
    assert expected == EXPECTED_AMBIGUOUS_CLAIMS
    shared = _secondary(normalized["human"][0]) & _secondary(normalized["rodents"][0])
    assert len(shared) == 433 and shared <= ambiguous  # claimed in both divisions
    accepted = {
        m.object_id  # type: ignore[attr-defined]
        for m in report.accepted.of("mapping")
        if m.method is MappingMethod.SOURCE_SECONDARY_ID  # type: ignore[attr-defined]
    }
    assert not ambiguous & accepted
    assert not accepted & {e.entity_id for r in results for e in r.entities}
    assert len(report.accepted.of("entity")) == sum(len(r.entities) for r in results)


@pytest.mark.parametrize(
    ("label", "taxa"),
    [
        (
            "5'-AMP-activated protein kinase catalytic subunit alpha-1",
            {"NCBITaxon:9606", "NCBITaxon:10090", "NCBITaxon:10116"},
        ),
        (
            "Serine/threonine-protein kinase mTOR",
            {"NCBITaxon:9606", "NCBITaxon:10090", "NCBITaxon:10116"},
        ),
        ("Serine/threonine-protein kinase ULK1", {"NCBITaxon:9606", "NCBITaxon:10090"}),
    ],
)
def test_same_name_across_species_stays_distinct(
    entities: dict[str, Entity],
    normalized: dict[str, tuple[UniProtResult, object]],
    label: str,
    taxa: set[str],
) -> None:
    found = [e for e in entities.values() if e.label == label and e.entity_type.value == "protein"]
    assert {e.taxon_id for e in found} == taxa
    assert len({e.entity_id for e in found}) == len(found) == len(taxa)  # one per species
    ids = {e.entity_id for e in found}
    exact = [
        m
        for res, _ in normalized.values()
        for m in res.mappings
        if m.relation is MappingRelation.EXACT and m.subject_id in ids
    ]
    assert all(m.object_id not in ids for m in exact)  # never mapped onto each other
    human = next(e for e in found if e.taxon_id == "NCBITaxon:9606")
    assert any(x.startswith("hgnc:") for x in human.xrefs)


def _signor_rows() -> list[dict[str, str]]:
    config = load_source_config(REPO / "configs" / "sources" / "signor.toml")
    try:
        text = read_verified_text(config, RAW)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip("SIGNOR snapshot not present")
        raise
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter="\t"))


def test_signor_protein_identifiers_resolve(
    normalized: dict[str, tuple[UniProtResult, object]], entities: dict[str, Entity]
) -> None:
    """How SIGNOR Oct2026 protein ids resolve (input for the S2-02c adapter)."""
    rows = _signor_rows()
    ids = {row[f"ID{side}"] for row in rows for side in "AB" if row[f"TYPE{side}"] == "protein"}
    # Only secondaries that survive build validation: exactly one claimant overall.
    owners: Counter[str] = Counter(
        str(m.object_id)
        for res, _ in normalized.values()
        for m in res.mappings
        if m.method is MappingMethod.SOURCE_SECONDARY_ID
    )
    secondary = {s for s, n in owners.items() if n == 1}
    outcome: Counter[str] = Counter()
    for value in ids:
        if "-PRO_" in value:
            outcome["chain_not_represented"] += 1
        elif re.fullmatch(r".+-\d+", value):
            hit = f"uniprot.isoform:{value}" in entities
            outcome["isoform" if hit else "isoform_unresolved"] += 1
        elif (entity := entities.get(f"uniprot:{value}")) is not None:
            outcome[f"protein {entity.taxon_id}"] += 1
        elif f"uniprot:{value}" in secondary:
            outcome["secondary_only"] += 1
        else:
            outcome["unresolved"] += 1
    assert outcome == {
        "protein NCBITaxon:9606": 8206,  # SIGNOR uses human accessions...
        "isoform": 27,
        "chain_not_represented": 18,
        "unresolved": 43,  # e.g. viral proteins: outside the human/rodent divisions
    }
    # ...also on rows whose experimental organism is not human: the experimental taxon
    # (TAX_ID) and the entity taxon are different facts (ADR 0009).
    mouse_rows = [
        row
        for row in rows
        if row["TAX_ID"] == "10090" and row["TYPEA"] == "protein" and row["TYPEB"] == "protein"
    ]
    taxa = Counter(
        entities[f"uniprot:{row['IDA']}"].taxon_id
        for row in mouse_rows
        if f"uniprot:{row['IDA']}" in entities
    )
    assert set(taxa) == {"NCBITaxon:9606"}


def test_ampk_and_mtorc1_members_are_human_proteins(entities: dict[str, Entity]) -> None:
    config = load_source_config(REPO / "configs" / "sources" / "signor_complexes.toml")
    try:
        text = read_verified_text(config, RAW)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip("SIGNOR complexes snapshot not present")
        raise
    rows = {r[0]: r for r in csv.reader(io.StringIO(text, newline=""), delimiter=";")}
    for complex_id, name in (("SIGNOR-C15", "AMPK"), ("SIGNOR-C3", "mTORC1")):
        assert rows[complex_id][1] == name
        members = [m.strip() for m in rows[complex_id][2].split(",")]
        resolved = [entities.get(f"uniprot:{m}") for m in members]
        assert all(
            e is not None and e.entity_type is EntityType.PROTEIN and e.taxon_id == "NCBITaxon:9606"
            for e in resolved
        ), members
    ampk = [entities[f"uniprot:{m.strip()}"].label for m in rows["SIGNOR-C15"][2].split(",")]
    assert all(str(label).startswith("5'-AMP-activated protein kinase") for label in ampk)
