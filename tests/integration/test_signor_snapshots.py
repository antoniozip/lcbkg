"""Opt-in: format contract of the pinned SIGNOR snapshots (``-m integration``, S2-02a).

Pins the structure the SIGNOR adapter (S2-02c) will rely on, so an upstream format
change fails here rather than being parsed permissively. Skipped when absent.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from pathlib import Path

import pytest

from lcbkg.sources.snapshot import (
    SnapshotError,
    SourceConfig,
    build_manifest,
    load_source_config,
    read_verified_text,
)

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
#: UniProtKB accession syntax as documented by UniProt (6 or 10 characters).
UNIPROT = r"[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}"
RELEASE_COLUMNS = [
    "ENTITYA", "TYPEA", "IDA", "DATABASEA", "ENTITYB", "TYPEB", "IDB", "DATABASEB",
    "EFFECT", "MECHANISM", "RESIDUE", "SEQUENCE", "TAX_ID", "CELL_DATA", "TISSUE_DATA",
    "MODULATOR_COMPLEX", "TARGET_COMPLEX", "MODIFICATIONA", "MODASEQ", "MODIFICATIONB",
    "MODBSEQ", "PMID", "DIRECT", "NOTES", "ANNOTATOR", "SENTENCE", "SIGNOR_ID",
]  # fmt: skip


def _member_kind(member: str) -> str:
    if re.fullmatch(UNIPROT, member):
        return "uniprot"
    if member.startswith("SIGNOR-"):
        return "signor"
    if member.startswith("CHEBI:"):
        return "chebi"
    return member  # anything else fails the set comparison and is shown


def _rows(name: str, delimiter: str) -> tuple[SourceConfig, list[list[str]]]:
    config = load_source_config(REPO / "configs" / "sources" / name)
    try:
        text = read_verified_text(config, RAW)  # verified and parsed from the same bytes
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip(f"{config.resource} snapshot not present")
        raise
    return config, list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


def test_release_format() -> None:
    config, rows = _rows("signor.toml", "\t")
    header, body = rows[0], rows[1:]
    assert header == RELEASE_COLUMNS
    assert len(body) == 43727
    assert {len(r) for r in body} == {len(RELEASE_COLUMNS)}
    ids = Counter(r[RELEASE_COLUMNS.index("SIGNOR_ID")] for r in body)
    assert max(ids.values()) == 1
    effects = Counter(r[RELEASE_COLUMNS.index("EFFECT")] for r in body)
    assert len(effects) == 12 and effects["form complex"] == 2869
    assert Counter(r[RELEASE_COLUMNS.index("DIRECT")] for r in body) == {
        "t": 37914,
        "f": 5812,
        "": 1,
    }
    taxa = Counter(r[RELEASE_COLUMNS.index("TAX_ID")] for r in body)
    assert len(taxa) == 35 and (taxa["-1"], taxa[""]) == (3737, 2087)
    notes = [r[RELEASE_COLUMNS.index("NOTES")].lower() for r in body]
    assert sum("inferred from" in n and "family member" in n for n in notes) == 475
    manifest = build_manifest(config, RAW, "snapshot/integration")
    assert manifest.release == "Oct2026" and manifest.files[0].sha256 == config.sha256


@pytest.mark.parametrize(
    ("name", "header", "rows", "unique_ids"),
    [
        ("signor_complexes.toml", ["SIGNOR ID", "COMPLEX NAME", "LIST OF ENTITIES"], 691, 691),
        ("signor_families.toml", ["SIGNOR ID", "PROT. FAMILY NAME", "LIST OF ENTITIES"], 92, 92),
        (
            "signor_phenotypes.toml",
            ["SIGNOR ID", "PHENOTYPE NAME", "PHENOTYPE DESCRIPTION"],
            1839,
            227,
        ),
        ("signor_stimuli.toml", ["SIGNOR ID", "STIMULUS NAME", "STIMULUS DESCRIPTION"], 252, 27),
    ],
)
def test_entity_list_format(name: str, header: list[str], rows: int, unique_ids: int) -> None:
    config, table = _rows(name, ";")
    assert table[0] == header
    body = table[1:]
    assert len(body) == rows and {len(r) for r in body} == {3}
    by_id: dict[str, set[tuple[str, ...]]] = {}
    for r in body:
        by_id.setdefault(r[0], set()).add(tuple(r))
    assert len(by_id) == unique_ids
    assert all(len(v) == 1 for v in by_id.values())  # repeats are verbatim duplicates
    if "LIST OF ENTITIES" in header:
        members = [m.strip() for r in body for m in r[2].split(",")]
        kinds = Counter(_member_kind(m) for m in members)
        expected = {"uniprot", "signor", "chebi"} if "COMPLEX" in header[1] else {"uniprot"}
        assert set(kinds) == expected, kinds
    manifest = build_manifest(config, RAW, "snapshot/integration")
    assert manifest.release is None  # dated snapshot, not an official SIGNOR release
    assert any(x.startswith("Retrieved by HTTP POST to ") for x in manifest.limitations)
