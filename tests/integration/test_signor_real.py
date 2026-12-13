"""Opt-in: SIGNOR Oct2026 normalized against UniProt 2026_04 identity (S2-02c).

Needs the pinned SIGNOR snapshots and the normalized UniProt identity datasets:

    lcbkg source normalize --config configs/sources/uniprot_sprot_human.toml \\
        --output data/normalized/uniprot/human-2026_04      (and rodents-2026_04)

Pins the row accounting and quarantine reasons, checks that no curator user name reaches
any output, that complexes with unresolved (e.g. viral) members get no taxon, and that the
SIGNOR records validate together with their identity datasets as `lcbkg build` would see
them. Complexes are addressed by their SIGNOR names, never by identifiers written by
hand. Skipped when inputs are absent. Slow (tens of minutes on a loaded machine).
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from pathlib import Path

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType
from lcbkg.sources.output import write_dataset
from lcbkg.sources.signor import ADAPTER_VERSION, SignorResult, SignorSnapshot, normalize_signor
from lcbkg.sources.signor_entities import Identity
from lcbkg.sources.signor_map import load_effect_map
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    load_source_config,
    read_verified_text,
)
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

pytestmark = [pytest.mark.integration, pytest.mark.slow]

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
IDENTITY = [REPO / "data" / "normalized" / "uniprot" / f"{d}-2026_04" for d in ("human", "rodents")]
CHEMISTRY = REPO / "data" / "normalized" / "chebi" / "258"
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"


def _snapshot(name: str) -> SignorSnapshot:
    config = load_source_config(REPO / "configs" / "sources" / name)
    try:
        text = read_verified_text(config, RAW)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip(f"{config.resource} snapshot not present")
        raise
    return SignorSnapshot(config, build_manifest(config, RAW, ADAPTER_VERSION), text)


@pytest.fixture(scope="module")
def run() -> tuple[SignorResult, SignorSnapshot, SignorSnapshot]:
    if not all((d / "entities.jsonl").is_file() for d in IDENTITY):
        pytest.skip("normalized UniProt identity datasets not present")
    if not (CHEMISTRY / "entities.jsonl").is_file():
        pytest.skip("normalized ChEBI dataset not present (S2-03b)")
    release = _snapshot("signor.toml")
    complexes = _snapshot("signor_complexes.toml")
    phenotypes = _snapshot("signor_phenotypes.toml")
    families = _snapshot("signor_families.toml")
    predicates = PredicateRegistry.load(PREDICATES)
    result = normalize_signor(
        release,
        complexes,
        phenotypes,
        families,
        identity=Identity.load(IDENTITY),
        chemistry=Identity.load([CHEMISTRY], frozenset({EntityType.CHEMICAL_ENTITY})),
        effects=load_effect_map(REPO / "ontologies/mappings/signor_effects.toml", predicates),
        predicates=predicates,
        registry=PrefixRegistry.load(),
    )
    return result, release, complexes


def test_row_accounting(run: tuple[SignorResult, SignorSnapshot, SignorSnapshot]) -> None:
    coverage = run[0].coverage
    assert coverage["rows"] == {"input": 43727, "accepted": 42281, "quarantined": 1446}
    assert coverage["row_quarantine_reasons"] == {
        "ambiguous_secondary_accession": 7,
        "dangling_signor_entity": 10,  # includes SIGNOR-PF33, absent from the families list
        "invalid_identifier": 10,
        "predicate_domain_violation": 84,
        "predicate_range_violation": 158,
        "protein_chain_not_represented": 74,
        "signor_entity_quarantined": 57,
        "source_inferred_without_premises": 475,  # = the S2-02a format count
        "unresolved_identifier": 150,
        "unsupported_entity_type": 436,  # stimuli, fusion proteins, antibodies
    }
    assert coverage["dropped_values"] == []
    assert (coverage["assertions"], coverage["evidence"]) == (38091, 43052)
    assert coverage["membership_assertions"] == 2799
    assert coverage["family_membership_assertions"] == 719
    assert coverage["complexes"]["accepted"] == 682
    assert coverage["entities_by_type"] == {
        "chemical_entity": 244,  # PubChem only: ChEBI chemicals come from ChEBI (S2-03b)
        "phenotype": 227,
        "protein_complex": 682,
        "protein_family": 89,
        "rna": 161,
    }
    assert coverage["rows_experimental_taxon_differs_from_entity_taxon"] == 4230
    # Accepted rows -> evidence 1:1, plus one membership evidence per accepted complex/family.
    assert coverage["evidence"] == (
        coverage["rows"]["accepted"]
        + coverage["complexes"]["accepted"]
        + coverage["families"]["accepted"]
    )


def test_no_curator_name_in_any_output(
    run: tuple[SignorResult, SignorSnapshot, SignorSnapshot], tmp_path: Path
) -> None:
    result, release, _ = run
    rows = list(csv.DictReader(io.StringIO(release.text, newline=""), delimiter="\t"))
    names = {r["ANNOTATOR"].strip() for r in rows} - {""}
    # Upstream slip: one ANNOTATOR cell (SIGNOR-282579) holds a drug name that is also an
    # entity name in other rows; values occurring in other columns are not user names and
    # legitimately appear in outputs through those columns.
    other_values = {v.strip() for r in rows for k, v in r.items() if k != "ANNOTATOR"}
    assert names & other_values == {"gemcitabine"}
    names -= other_values
    out = tmp_path / "out"
    write_dataset(
        out,
        {
            "entity": list(result.entities),
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
        },
        result.quarantine,
        result.coverage,
    )
    text = "".join(p.read_text("utf-8") for p in sorted(out.iterdir()))
    assert "ANNOTATOR" not in text
    assert not [n for n in names if f'"{n}"' in text]


def _complexes_by_name(snapshot: SignorSnapshot) -> dict[str, str]:
    reader = csv.reader(io.StringIO(snapshot.text, newline=""), delimiter=";")
    return {row[1]: row[0] for row in list(reader)[1:]}


def test_complex_taxa(run: tuple[SignorResult, SignorSnapshot, SignorSnapshot]) -> None:
    result, _, complexes = run
    by_name = _complexes_by_name(complexes)
    entities = {e.entity_id: e for e in result.entities}
    for name in ("AMPK", "mTORC1"):
        assert entities[f"signor:{by_name[name]}"].taxon_id == "NCBITaxon:9606"
    rejected = {q.record_id for q in result.quarantine if q.record_type == "entity"}
    for name in ("Spike protein-ACE2", "CoV2 Spike protein-ACE2"):  # viral member unresolved
        assert f"signor:{by_name[name]}" in rejected
    assert Counter(q.reason_codes[0] for q in result.quarantine if q.record_type == "entity") == {
        "complex_taxon_undetermined": 9,
        "family_taxon_undetermined": 3,
    }


@pytest.mark.scientific
def test_family_taxa(run: tuple[SignorResult, SignorSnapshot, SignorSnapshot]) -> None:
    """ADR 0010: 89 families accepted (all human), 3 rejected (S2-02e measurement)."""
    result, _, _ = run
    families = {e.entity_id: e for e in result.entities if e.entity_type.value == "protein_family"}
    assert len(families) == 89
    assert {e.taxon_id for e in families.values()} == {"NCBITaxon:9606"}
    assert families["signor:SIGNOR-PF24"].label == "AKT"
    rejected = {
        q.record_id
        for q in result.quarantine
        if q.record_type == "entity" and q.reason_codes == ("family_taxon_undetermined",)
    }
    # Interferon-type-I (ambiguous secondary), Viral protein, RING E3 ligase (unresolved)
    assert rejected == {"signor:SIGNOR-PF50", "signor:SIGNOR-PF88", "signor:SIGNOR-PF106"}
    # HLA2 beta chain lists P01911 and P01912, now a secondary accession of P01911
    assert result.coverage["families"]["member_problems"] == {"duplicate_member": 1}


def test_validates_with_identity_datasets(
    run: tuple[SignorResult, SignorSnapshot, SignorSnapshot], tmp_path: Path
) -> None:
    """SIGNOR + UniProt human + rodents + ChEBI together, as `lcbkg build` would see them."""
    result = run[0]
    out = tmp_path / "signor"
    write_dataset(
        out,
        {
            "entity": list(result.entities),
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
        },
        [],
        {},
    )
    datasets = [load_dataset(d) for d in (out, *IDENTITY, CHEMISTRY)]
    combined, prior = datasets[0]
    for dataset, quarantine in datasets[1:]:
        for record_type, items in dataset.records.items():
            combined.records[record_type].extend(items)
        prior += quarantine
    report = validate_dataset(combined, PrefixRegistry.load(), prior_quarantine=prior)
    new = report.quarantined[len(prior) :]
    codes = Counter(code for q in new for code in q.reason_codes)
    assert codes == {"secondary_id_shared": 2679}  # identity-side only (S2-02b); ChEBI adds none
    assert len(report.accepted.of("assertion")) == 38091  # every SIGNOR assertion accepted
