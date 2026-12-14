"""``lcbkg source normalize`` for Reactome: per-species datasets and shared entities (S2-04b)."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from test_reactome import FIXTURES, _doc, _identity
from test_reactome_events import _chemistry

from lcbkg import cli
from lcbkg.sources.chebi_seeds import reactome_chebi_ids
from lcbkg.sources.output import write_dataset
from lcbkg.sources.snapshot import fetch, load_source_config


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Homo_sapiens.owl", (FIXTURES / "Homo_sapiens_mini.owl").read_bytes())
        archive.writestr("Mus_musculus.owl", (FIXTURES / "Mus_musculus_mini.owl").read_bytes())
    return buffer.getvalue()


@pytest.fixture
def setup(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    data = _zip()
    source = tmp_path / "biopax.zip"
    source.write_bytes(data)
    config = tmp_path / "reactome.toml"
    config.write_text(
        "\n".join(
            [
                "[source]",
                'resource = "Reactome"',
                'release = "98"',
                f'url = "{source.as_uri()}"',
                'file_name = "biopax.zip"',
                f'sha256 = "{hashlib.sha256(data).hexdigest()}"',
                f"size_bytes = {len(data)}",
                'compression = "zip"',
                'license_id = "CC0-1.0"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    raw = tmp_path / "raw"
    fetch(load_source_config(config), raw, allow_file_url=True)
    human, mouse = _doc("Homo_sapiens_mini.owl"), _doc("Mus_musculus_mini.owl")
    _, h_entities, h_maps = _identity(human)
    _, m_entities, _ = _identity(mouse)
    proteins = tmp_path / "uniprot"
    by_id = {e.entity_id: e for e in [*h_entities, *m_entities]}
    write_dataset(proteins, {"entity": list(by_id.values()), "mapping": list(h_maps)}, [], {})
    chem_identity = _chemistry(human)
    chem = tmp_path / "chebi"
    write_dataset(chem, {"entity": list(chem_identity.entities.values())}, [], {})
    return config, raw, proteins, chem


def _ids(path: Path) -> list[str]:
    return [json.loads(line)["entity_id"] for line in path.read_text("utf-8").splitlines()]


def test_cli_writes_species_and_shared_datasets(
    setup: tuple[Path, Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config, raw, proteins, chem = setup
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(config), "--raw-root", str(raw)]
    args += ["--identity", str(proteins), "--chemistry", str(chem), "--output", str(out)]
    assert cli.main(args) == 1  # quarantine present (host-pathogen complex, mixed set ...)
    assert sorted(p.name for p in out.iterdir()) == ["homo_sapiens", "mus_musculus", "shared"]
    printed = capsys.readouterr().out
    assert "homo_sapiens" in printed and "shared" in printed
    shared = _ids(out / "shared" / "entities.jsonl")
    assert len(shared) == len(set(shared)) and "reactome:R-ALL-9674075" in shared
    for species in ("homo_sapiens", "mus_musculus"):
        assert not [
            i for i in _ids(out / species / "entities.jsonl") if i.startswith("reactome:R-ALL-")
        ]
    assert (out / "homo_sapiens" / "reactions.jsonl").is_file()
    assert not (out / "homo_sapiens" / "manifests.jsonl").exists()  # once, in shared
    assert (out / "shared" / "manifests.jsonl").is_file()
    coverage = json.loads((out / "homo_sapiens" / "coverage.json").read_text("utf-8"))
    assert coverage["snapshot"].startswith("Reactome@") and coverage["events"]["events"]


def test_cli_requires_identity_and_chemistry(
    setup: tuple[Path, Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config, raw, proteins, _ = setup
    args = ["source", "normalize", "--config", str(config), "--raw-root", str(raw)]
    assert cli.main([*args, "--identity", str(proteins), "--output", str(tmp_path / "o")]) == 1
    assert "--chemistry" in capsys.readouterr().err


def test_reactome_chebi_seeds_from_the_zip() -> None:
    seeds = reactome_chebi_ids(_zip())
    assert {"CHEBI:30616", "CHEBI:456216"} <= seeds
    assert all(s.startswith("CHEBI:") for s in seeds)


def test_failure_mid_run_leaves_no_partial_output(
    setup: tuple[Path, Path, Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import lcbkg.sources.reactome_events as events

    real = events.normalize_events

    def failing(doc, name, *args, **kwargs):  # type: ignore[no-untyped-def]
        if name == "Mus_musculus.owl":
            raise ValueError("simulated failure in the second species file")
        return real(doc, name, *args, **kwargs)

    monkeypatch.setattr(events, "normalize_events", failing)
    config, raw, proteins, chem = setup
    out = tmp_path / "out"
    args = ["source", "normalize", "--config", str(config), "--raw-root", str(raw)]
    args += ["--identity", str(proteins), "--chemistry", str(chem), "--output", str(out)]
    assert cli.main(args) == 1
    assert not out.exists()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".out")]  # staging removed
