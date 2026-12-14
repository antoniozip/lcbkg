"""``lcbkg source normalize`` for ChEBI, seeded from the Rhea and SIGNOR snapshots (S2-03b)."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from lcbkg import cli
from lcbkg.sources.snapshot import fetch, load_source_config

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SOURCES = {  # config name -> (resource, fixture file, published name, gzip?)
    "chebi.toml": ("ChEBI", FIXTURES / "chebi" / "chebi_mini.obo", "chebi.obo.gz", True),
    "rhea.toml": ("Rhea", FIXTURES / "rhea" / "rhea_mini.rdf", "rhea.rdf.gz", True),
    "signor.toml": ("SIGNOR", FIXTURES / "signor" / "release_mini.tsv", "release.tsv", False),
    "signor_complexes.toml": (
        "SIGNOR-complexes",
        FIXTURES / "signor" / "complexes_mini.csv",
        "complexes.csv",
        False,
    ),
}
RELEASES = {"chebi.toml": "258", "rhea.toml": "143"}


def _setup(tmp_path: Path, skip: str | None = None) -> tuple[Path, Path]:
    data, configs, raw = tmp_path / "data", tmp_path / "configs", tmp_path / "raw"
    data.mkdir()
    configs.mkdir()
    for name, (resource, fixture, published, compress) in SOURCES.items():
        payload = fixture.read_bytes()
        payload = gzip.compress(payload, mtime=0) if compress else payload
        (data / published).write_bytes(payload)
        lines = [
            "[source]",
            f'resource = "{resource}"',
            f'release = "{RELEASES.get(name, "Oct2026")}"',
            f'url = "{(data / published).as_uri()}"',
            f'file_name = "{published}"',
            f'sha256 = "{hashlib.sha256(payload).hexdigest()}"',
            f"size_bytes = {len(payload)}",
            'license_id = "CC-BY-4.0"',
        ]
        if compress:
            lines.append('compression = "gzip"')
        (configs / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        if name != skip:
            fetch(load_source_config(configs / name), raw, allow_file_url=True)
    return configs, raw


def test_cli_normalize_chebi(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    configs, raw = _setup(tmp_path)
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(configs / "chebi.toml"), "--raw-root", str(raw)]
    assert cli.main([*args, "--output", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "subset:" in printed and "unresolved seeds:" in printed
    for name in ("entities.jsonl", "ontology_relations.jsonl", "mappings.jsonl", "manifests.jsonl"):
        assert (out / name).is_file(), name
    resources = sorted(
        json.loads(m)["resource"] for m in (out / "manifests.jsonl").read_text("utf-8").splitlines()
    )
    # Only ChEBI's own manifest: the seed snapshots' manifests belong to the Rhea and SIGNOR
    # datasets (a copy here would collide with them at build: duplicate_id).
    assert resources == ["ChEBI"]
    entity_ids = {
        json.loads(e)["entity_id"] for e in (out / "entities.jsonl").read_text("utf-8").splitlines()
    }
    assert {"CHEBI:15422", "CHEBI:30616", "CHEBI:15377", "CHEBI:15379"} <= entity_ids
    coverage = json.loads((out / "coverage.json").read_text("utf-8"))
    assert coverage["seeds"]["unresolved"]  # Rhea fixture ids absent from the ChEBI fixture
    assert coverage["seed_sources"] == {"Rhea": 21, "SIGNOR": 3}
    assert [s.split("@")[0] for s in coverage["seed_snapshots"]] == [
        "Rhea",
        "SIGNOR",
        "SIGNOR-complexes",
    ]


def test_cli_chebi_missing_seed_snapshot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configs, raw = _setup(tmp_path, skip="signor_complexes.toml")
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(configs / "chebi.toml"), "--raw-root", str(raw)]
    assert cli.main([*args, "--output", str(out)]) == 1
    assert "snapshot not found" in capsys.readouterr().err
    assert not out.exists()


def test_reactome_seeds_only_with_explicit_flag(tmp_path: Path) -> None:
    """A reactome.toml next to chebi.toml changes nothing unless --with-reactome is given."""
    configs, raw = _setup(tmp_path)
    (configs / "reactome.toml").write_text("[source]\n", encoding="utf-8")  # unusable on purpose
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(configs / "chebi.toml"), "--raw-root", str(raw)]
    assert cli.main([*args, "--output", str(out)]) == 0  # not read without the flag
    coverage = json.loads((out / "coverage.json").read_text("utf-8"))
    assert "Reactome" not in coverage["seed_sources"]
    assert cli.main([*args, "--with-reactome", "--output", str(tmp_path / "o2")]) != 0
