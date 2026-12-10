"""UniProt flat-file adapter tests on a synthetic fixture (S2-02b)."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from lcbkg import cli
from lcbkg.contracts import Entity, MappingRecord
from lcbkg.contracts.vocab import EntityType, MappingMethod, MappingRelation
from lcbkg.sources import uniprot_flat as flat
from lcbkg.sources.output import write_dataset
from lcbkg.sources.snapshot import (
    SnapshotError,
    SourceConfig,
    build_manifest,
    fetch,
    iter_verified_lines,
    read_verified_text,
)
from lcbkg.sources.uniprot import UniProtResult, normalize_uniprot
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "uniprot" / "sprot_mini.dat"


@pytest.fixture(scope="module")
def registry() -> PrefixRegistry:
    return PrefixRegistry.load()


def _gz_config(path: Path, **overrides: object) -> SourceConfig:
    data = path.read_bytes()
    fields: dict[str, object] = {
        "resource": "UniProtKB-SwissProt-synthetic",
        "release": "2099_01",
        "url": path.as_uri(),
        "file_name": "sprot_mini.dat.gz",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "compression": "gzip",
    }
    return SourceConfig.model_validate({**fields, **overrides})


@pytest.fixture
def gz_source(tmp_path: Path) -> tuple[SourceConfig, Path]:
    upstream = tmp_path / "upstream.dat.gz"
    upstream.write_bytes(gzip.compress(FIXTURE.read_bytes(), mtime=0))
    config = _gz_config(upstream)
    raw = tmp_path / "raw"
    fetch(config, raw, allow_file_url=True)
    return config, raw


@pytest.fixture
def result(
    gz_source: tuple[SourceConfig, Path], registry: PrefixRegistry
) -> tuple[UniProtResult, object]:
    config, raw = gz_source
    manifest = build_manifest(config, raw, "uniprot-flat/test")
    return normalize_uniprot(iter_verified_lines(config, raw), config, registry, manifest), manifest


def _entities(res: UniProtResult) -> dict[str, Entity]:
    return {e.entity_id: e for e in res.entities}


def _mappings(res: UniProtResult, method: MappingMethod) -> list[MappingRecord]:
    return [m for m in res.mappings if m.method is method]


def test_protein_identity_taxon_names_and_gene_xrefs(result) -> None:  # type: ignore[no-untyped-def]
    entities = _entities(result[0])
    human = entities["uniprot:Q9ZZZ1"]
    assert human.entity_type is EntityType.PROTEIN
    assert human.taxon_id == "NCBITaxon:9606"
    assert human.label == "Synthetic kinase alpha"  # evidence tag stripped
    # Own short/alternative names only: no chain name, no CD antigen, no gene symbol.
    assert human.synonyms == ("SK-alpha", "Synthetic AMP kinase")
    assert set(human.xrefs) == {"hgnc:99999", "NCBIGene:999999"}  # genes, not identities
    assert entities["uniprot:P9ZZZ5"].xrefs == ("MGI:9999999",)
    assert entities["uniprot:A9ZZZ4"].xrefs == ("rgd:1234567",)
    assert entities["uniprot:A9ZZZ4"].taxon_id == "NCBITaxon:10116"  # OX evidence stripped


def test_same_label_in_two_species_stays_two_entities(result) -> None:  # type: ignore[no-untyped-def]
    entities = _entities(result[0])
    same = [e for e in entities.values() if e.label == "Synthetic kinase alpha"]
    assert {(e.entity_id, e.taxon_id) for e in same} == {
        ("uniprot:Q9ZZZ1", "NCBITaxon:9606"),
        ("uniprot:P9ZZZ5", "NCBITaxon:10090"),
    }
    exact = _mappings(result[0], MappingMethod.SOURCE_SECONDARY_ID)
    assert all(m.object_id not in {"uniprot:Q9ZZZ1", "uniprot:P9ZZZ5"} for m in exact)


def test_isoforms_of_own_accession_only(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    isoforms = {e.entity_id: e for e in res.entities if e.entity_type is EntityType.PROTEIN_ISOFORM}
    assert set(isoforms) == {
        "uniprot.isoform:Q9ZZZ1-1",
        "uniprot.isoform:Q9ZZZ1-2",
        "uniprot.isoform:Q9ZZZ1-3",
        "uniprot.isoform:A9ZZZ4-1",
        "uniprot.isoform:A9ZZZ4-2",  # valid only with the uniprot.isoform pattern override
    }
    two = isoforms["uniprot.isoform:Q9ZZZ1-2"]
    assert (two.label, two.synonyms, two.taxon_id) == (
        "Synthetic kinase alpha isoform 2",
        ("Short form",),
        "NCBITaxon:9606",
    )
    assert res.coverage["isoform_ids"] == {
        "alias": 1,
        "created": 5,
        "entry_secondary_accession": 1,
        "other_entry_accession": 2,
    }
    three = isoforms["uniprot.isoform:Q9ZZZ1-3"]
    assert three.synonyms == ("Bcl-X(L) form",)  # hyphen-wrapped CC line rejoined
    aliases = [
        (m.subject_id, m.object_id)
        for m in res.mappings
        if m.method is MappingMethod.SOURCE_XREF and m.relation is MappingRelation.EXACT
    ]
    assert aliases == [("uniprot.isoform:Q9ZZZ1-3", "uniprot.isoform:Q9ZZZ1-5")]
    assert res.coverage["isoform_sequence"] == {
        "Displayed": 2,
        "External": 1,
        "Not described": 2,
        "described": 2,
    }
    links = {m.subject_id: m for m in res.mappings if m.relation is MappingRelation.BROAD}
    assert set(links) == set(isoforms)
    link = links["uniprot.isoform:Q9ZZZ1-2"]
    assert (link.relation, link.object_id) == (MappingRelation.BROAD, "uniprot:Q9ZZZ1")


def test_secondary_accessions_all_claims_emitted_ambiguity_decided_at_build(
    result, tmp_path: Path, registry: PrefixRegistry
) -> None:  # type: ignore[no-untyped-def]
    res, _manifest = result
    exact = _mappings(res, MappingMethod.SOURCE_SECONDARY_ID)
    assert sorted((m.subject_id, m.relation, m.object_id) for m in exact) == [
        ("uniprot:P9ZZZ5", MappingRelation.EXACT, "uniprot:A9ZZZ4"),  # a primary
        ("uniprot:P9ZZZ5", MappingRelation.EXACT, "uniprot:Q9ZZZ3"),  # shared
        ("uniprot:Q9ZZZ1", MappingRelation.EXACT, "uniprot:Q9ZZZ2"),
        ("uniprot:Q9ZZZ1", MappingRelation.EXACT, "uniprot:Q9ZZZ3"),  # shared
    ]
    assert res.coverage["secondary_accessions"] == {
        "mapped": 4,
        "ambiguous_within_file_quarantined_at_build": {"is_primary": 1, "shared": 2},
    }
    assert not [q for q in res.quarantine if q.record_type == "mapping"]
    out = tmp_path / "normalized"
    write_dataset(
        out, {"entity": list(res.entities), "mapping": list(res.mappings)}, res.quarantine, {}
    )
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, registry, prior_quarantine=quarantine)
    new = report.quarantined[len(quarantine) :]
    assert sorted((q.reason_codes, q.raw["object_id"]) for q in new) == [
        # mouse entry claiming the rat entry's primary: also a cross-species exact mapping
        (("cross_species_exact_mapping", "secondary_id_is_primary"), "uniprot:A9ZZZ4"),
        (("secondary_id_shared",), "uniprot:Q9ZZZ3"),
        (("secondary_id_shared",), "uniprot:Q9ZZZ3"),
    ]


def test_entry_quarantine_and_accounting(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    entry_codes = sorted(
        (q.record_id, q.reason_codes[0]) for q in res.quarantine if q.record_type == "entity"
    )
    assert entry_codes == [
        ("uniprot:B9ZZZ0", "not_reviewed_entry"),
        ("uniprot:C9ZZZ0", "taxon_not_unique"),
        ("uniprot:D9ZZZ0", "duplicate_accession"),
        ("uniprot:D9ZZZ0", "duplicate_accession"),
        ("uniprot:E9ZZZ0", "flatfile_syntax_error"),
        ("uniprot:F9ZZZ0", "flatfile_syntax_error"),  # DE item without ';' is never dropped
    ]
    entries = res.coverage["entries"]
    assert entries == {"input": 9, "accepted": 3, "quarantined": 6}  # trailing blank: no entry
    assert entries["input"] == entries["accepted"] + entries["quarantined"]
    assert res.coverage["dropped_values"] == [["A9ZZZ4", "DR RGD", "12"]]
    assert res.coverage["names_not_imported"] == {
        "AltName.CD_antigen": 1,
        "RecName.EC": 1,
        "component_name": 3,  # Includes and Contains
    }
    assert res.coverage["flags"] == {"Precursor": 1}


def test_written_dataset_validates(result, tmp_path: Path, registry: PrefixRegistry) -> None:  # type: ignore[no-untyped-def]
    res, manifest = result
    out = tmp_path / "normalized"
    write_dataset(
        out,
        {
            "entity": list(res.entities),
            "mapping": list(res.mappings),
            "source_manifest": [manifest],
        },
        res.quarantine,
        res.coverage,
    )
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, registry, prior_quarantine=quarantine)
    assert len(report.quarantined) == len(quarantine) + 3  # the ambiguous secondaries only
    assert len(report.accepted.of("entity")) == 8
    assert len(report.accepted.of("mapping")) == 7
    assert manifest.release == "2099_01"


def test_normalization_is_deterministic(
    gz_source: tuple[SourceConfig, Path], registry: PrefixRegistry
) -> None:
    config, raw = gz_source
    manifest = build_manifest(config, raw, "uniprot-flat/test")
    first = normalize_uniprot(iter_verified_lines(config, raw), config, registry, manifest)
    second = normalize_uniprot(iter_verified_lines(config, raw), config, registry, manifest)
    assert first.entities == second.entities
    assert first.mappings == second.mappings


# --- flat-file parser -------------------------------------------------------------


def test_unterminated_entry_and_stray_sequence_are_errors() -> None:
    entries = list(
        flat.iter_entries(["ID   X  Reviewed;  1 AA.\n", "     MSTN\n", "AC   P9ZZZ5;\n"])
    )
    assert len(entries) == 1
    assert any("sequence data outside SQ" in e for e in entries[0].errors)
    assert any("without '//'" in e for e in entries[0].errors)


def test_blank_line_is_an_error() -> None:
    (entry,) = flat.iter_entries(["ID   X  Reviewed;  1 AA.\n", "\n", "//\n"])
    assert entry.errors and "unrecognized line" in entry.errors[0]


def test_strip_evidence_only_removes_eco_tags() -> None:
    assert flat.strip_evidence("Foo {ECO:1} {ECO:2|PubMed:3}") == "Foo"
    assert flat.strip_evidence("Protein {X}") == "Protein {X}"


def test_non_ascii_digits_rejected(registry: PrefixRegistry) -> None:
    assert registry.check("uniprot.isoform:P12345-\u0663") is not None
    assert registry.check("hgnc:\u0661\u0662") is not None


def test_subname_and_unknown_de_lines_are_errors() -> None:
    entry = flat.FlatEntry(1, (("DE", "SubName: Full=x;"), ("DE", "Weird: y")))
    assert len(flat.names(entry).errors) == 2


# --- gzip snapshots -------------------------------------------------------------------


def test_gzip_snapshot_streams_verified_text(gz_source: tuple[SourceConfig, Path]) -> None:
    config, raw = gz_source
    assert "".join(iter_verified_lines(config, raw)) == FIXTURE.read_text("utf-8")
    with pytest.raises(SnapshotError, match="compressed"):
        read_verified_text(config, raw)


def test_corrupt_gzip_with_matching_pin_fails_while_reading(tmp_path: Path) -> None:
    upstream = tmp_path / "bad.dat.gz"
    upstream.write_bytes(gzip.compress(b"ID   X\n" * 1000, mtime=0)[:-30])  # truncated stream
    config = _gz_config(upstream)
    raw = tmp_path / "raw"
    with pytest.raises(SnapshotError, match="unreadable gzip"):
        fetch(config, raw, allow_file_url=True)  # pin matches; verify decompresses fully
    with pytest.raises(SnapshotError, match="unreadable gzip"):
        list(iter_verified_lines(config, raw))


def test_gzip_snapshot_altered_after_fetch_fails_before_any_line(
    gz_source: tuple[SourceConfig, Path],
) -> None:
    config, raw = gz_source
    path = raw / config.resource.lower() / config.release / config.file_name
    path.chmod(0o644)
    path.write_bytes(gzip.compress(b"ID   X  Reviewed;  1 AA.\n//\n", mtime=0))
    lines = iter_verified_lines(config, raw)
    with pytest.raises(SnapshotError, match=r"size|sha256"):
        next(lines)


def test_data_version_requires_uncompressed(tmp_path: Path) -> None:
    path = tmp_path / "x.gz"
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match="compression"):
        _gz_config(path, data_version="releases/2099-01-01")


def test_cli_normalize_uniprot(
    gz_source: tuple[SourceConfig, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config, raw = gz_source
    config_path = tmp_path / "uniprot.toml"
    lines = ["[source]"] + [
        f"{k} = {json.dumps(v)}"
        for k, v in config.model_dump(mode="json").items()
        if v is not None and v != []
    ]
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(config_path), "--raw-root", str(raw)]
    assert cli.main([*args, "--output", str(out)]) == 1  # quarantine present -> exit 1
    assert "entries: 9  accepted: 3  quarantined: 6" in capsys.readouterr().out
    assert (out / "entities.jsonl").is_file()
    coverage = json.loads((out / "coverage.json").read_text("utf-8"))
    assert coverage["source"]["adapter_version"] == "uniprot-flat/0.1.0"


# --- prefix registry pattern override ---------------------------------------------------


def test_isoform_pattern_override_is_the_accession_pattern(registry: PrefixRegistry) -> None:
    accession = registry.get("uniprot")
    isoform = registry.get("uniprot.isoform")
    assert accession and isoform and accession.pattern and isoform.pattern
    assert isoform.pattern == accession.pattern[:-1] + r"-\d+$"
    assert registry.check("uniprot.isoform:A9ZZZ4-2") is None
    assert registry.check("uniprot.isoform:A0A024RBG1-3") is None  # 10-character accession
    assert registry.check("uniprot.isoform:A9ZZZ4") is not None  # suffix required


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"upstream_pattern": "^x$"}, "stale"),
        ({"prefix": "nope"}, "unregistered"),
        ({"reason": " "}, "reason"),
    ],
)
def test_pattern_override_guards(tmp_path: Path, change: dict[str, str], message: str) -> None:
    source = Path(__file__).resolve().parents[3] / "ontologies" / "prefixes"
    for name in ("bioregistry_subset.json", "local_prefixes.json"):
        (tmp_path / name).write_bytes((source / name).read_bytes())
    local = json.loads((tmp_path / "local_prefixes.json").read_text("utf-8"))
    local["pattern_overrides"][0].update(change)
    (tmp_path / "local_prefixes.json").write_text(json.dumps(local), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        PrefixRegistry.load(tmp_path)
