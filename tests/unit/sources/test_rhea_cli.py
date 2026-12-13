"""``lcbkg source normalize`` for Rhea on the release-143 fixture (S2-03a)."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest
from rhea_support import FIXTURES, chemistry_records, proteins

from lcbkg import cli
from lcbkg.sources.output import write_dataset
from lcbkg.sources.rhea_rdf import parse_rhea_rdf
from lcbkg.sources.snapshot import fetch, load_source_config

FILES = {
    "rhea.toml": ("Rhea", "rhea.rdf.gz", "gzip"),
    "rhea_directions.toml": ("Rhea-directions", "rhea_directions_mini.tsv", None),
    "rhea2uniprot_sprot.toml": ("Rhea-UniProt-SwissProt", "rhea2uniprot_mini.tsv", None),
}


@pytest.fixture
def setup(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Configs, a raw root with fetched snapshots, and chemistry/protein dataset dirs."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "rhea.rdf.gz").write_bytes(
        gzip.compress((FIXTURES / "rhea_mini.rdf").read_bytes(), mtime=0)
    )
    for name in ("rhea_directions_mini.tsv", "rhea2uniprot_mini.tsv"):
        (data / name).write_bytes((FIXTURES / name).read_bytes())
    configs, raw = tmp_path / "configs", tmp_path / "raw"
    configs.mkdir()
    for config_name, (resource, file_name, compression) in FILES.items():
        payload = (data / file_name).read_bytes()
        lines = [
            "[source]",
            f'resource = "{resource}"',
            'release = "143"',
            f'url = "{(data / file_name).as_uri()}"',
            f'file_name = "{file_name}"',
            f'sha256 = "{hashlib.sha256(payload).hexdigest()}"',
            f"size_bytes = {len(payload)}",
            'license_id = "CC-BY-4.0"',
        ]
        if compression:
            lines.append(f'compression = "{compression}"')
        (configs / config_name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        fetch(load_source_config(configs / config_name), raw, allow_file_url=True)
    parse = parse_rhea_rdf((FIXTURES / "rhea_mini.rdf").read_bytes())
    entities, mappings = chemistry_records(parse)
    chem = tmp_path / "chebi"
    write_dataset(chem, {"entity": list(entities), "mapping": list(mappings)}, [], {})
    prot = tmp_path / "uniprot"
    write_dataset(prot, {"entity": list(proteins().entities.values())}, [], {})
    return configs, raw, chem, prot


def test_cli_normalize_rhea(
    setup: tuple[Path, Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configs, raw, chem, prot = setup
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(configs / "rhea.toml"), "--raw-root", str(raw)]
    args += ["--identity", str(prot), "--chemistry", str(chem), "--output", str(out)]
    assert cli.main(args) == 1  # quarantine present (obsolete ChEBI, master mismatch)
    printed = capsys.readouterr().out
    assert "reactions: 10  accepted: 7  quarantined: 1" in printed
    assert "catalysis assertions: 3" in printed
    for name in (
        "reactions.jsonl",
        "entities.jsonl",
        "ontology_relations.jsonl",
        "assertions.jsonl",
        "evidence.jsonl",
        "manifests.jsonl",
    ):
        assert (out / name).is_file(), name
    manifests = (out / "manifests.jsonl").read_text("utf-8").splitlines()
    assert sorted(json.loads(m)["resource"] for m in manifests) == [
        "Rhea",
        "Rhea-UniProt-SwissProt",
        "Rhea-directions",
    ]
    coverage = json.loads((out / "coverage.json").read_text("utf-8"))
    assert coverage["catalysis"]["assertions"] == 3
    assert {"chemistry_identity", "protein_identity"} <= set(coverage)  # no manifests here


def test_cli_rhea_requires_chemistry(
    setup: tuple[Path, Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configs, raw, _, prot = setup
    args = ["source", "normalize", "--config", str(configs / "rhea.toml"), "--raw-root", str(raw)]
    args += ["--identity", str(prot), "--output", str(tmp_path / "out")]
    assert cli.main(args) == 1
    assert "--chemistry" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
