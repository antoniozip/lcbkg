"""Snapshot fetch/verify/manifest tests using file:// URLs (offline, S2-01a)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lcbkg import cli
from lcbkg.sources.snapshot import (
    SnapshotError,
    SourceConfig,
    build_manifest,
    fetch,
    load_source_config,
    snapshot_dir,
    verify_snapshot,
)

OBO = "format-version: 1.2\ndata-version: releases/2099-01-01\n\n[Term]\nid: EX:1\nname: x\n"
REPO = Path(__file__).resolve().parents[3]


def _config(src: Path, **overrides: object) -> SourceConfig:
    data = src.read_bytes()
    fields: dict[str, object] = {
        "resource": "EX",
        "release": "2099-01-01",
        "url": src.as_uri(),
        "file_name": "ex.obo",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "data_version": "releases/2099-01-01",
        "license_id": "CC0-1.0",
        "redistribution": "permitted",
    }
    return SourceConfig.model_validate({**fields, **overrides})


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    path = tmp_path / "upstream.obo"
    path.write_text(OBO, encoding="utf-8")
    return path


def test_fetch_verifies_and_freezes(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    path = fetch(_config(upstream), raw)
    assert path == raw / "ex" / "2099-01-01" / "ex.obo"
    assert not path.stat().st_mode & 0o222  # read-only
    assert (path.parent / "RETRIEVED_AT").read_text().strip().endswith("Z")
    assert fetch(_config(upstream), raw) == path  # existing snapshot: verify only


def test_fetch_rejects_mismatching_download(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    with pytest.raises(SnapshotError, match="does not match pin"):
        fetch(_config(upstream, sha256="0" * 64), raw)
    directory = snapshot_dir(_config(upstream), raw)
    assert list(directory.iterdir()) == []  # nothing kept, no .partial left


def test_verify_detects_tampering_and_wrong_version(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    path = fetch(_config(upstream), raw)
    with pytest.raises(SnapshotError, match="data-version"):
        verify_snapshot(_config(upstream, data_version="releases/2000-01-01"), raw)
    path.chmod(0o644)
    path.write_text(OBO.replace("name: x", "name: y"), encoding="utf-8")
    with pytest.raises(SnapshotError, match="sha256"):
        verify_snapshot(_config(upstream), raw)
    with pytest.raises(SnapshotError, match="not found"):
        verify_snapshot(_config(upstream, release="2000-01-01"), raw)


def test_manifest_from_snapshot(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    fetch(_config(upstream), raw)
    manifest = build_manifest(_config(upstream), raw, "snapshot/test")
    assert manifest.release == "2099-01-01"
    assert manifest.snapshot_id.startswith("ex-2099-01-01-")
    assert manifest.files[0].sha256 == _config(upstream).sha256
    assert manifest.retrieval_timestamp.tzinfo is not None
    assert "File header data-version: releases/2099-01-01." in manifest.limitations


def test_manifest_requires_retrieval_record(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    fetch(_config(upstream), raw)
    record = snapshot_dir(_config(upstream), raw) / "RETRIEVED_AT"
    record.chmod(0o644)
    record.unlink()
    with pytest.raises(SnapshotError, match="RETRIEVED_AT"):
        build_manifest(_config(upstream), raw, "snapshot/test")


@pytest.mark.parametrize("name", ["go.toml", "ro.toml"])
def test_repository_source_configs_load(name: str) -> None:
    config = load_source_config(REPO / "configs" / "sources" / name)
    assert config.data_version == f"releases/{config.release}" or config.resource == "GO"
    assert config.license_id in {"CC-BY-4.0", "CC0-1.0"}


def test_cli_source_commands(
    upstream: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config_path = tmp_path / "ex.toml"
    config = _config(upstream)
    lines = ["[source]"] + [
        f"{k} = {json.dumps(v)}"
        for k, v in config.model_dump(mode="json").items()
        if v is not None  # TOML has no null; absent means default
    ]
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    raw = str(tmp_path / "raw")
    base = ["--config", str(config_path), "--raw-root", raw]
    assert cli.main(["source", "verify", *base]) == 1  # not fetched yet
    assert cli.main(["source", "fetch", *base]) == 0
    assert cli.main(["source", "verify", *base]) == 0
    capsys.readouterr()
    assert cli.main(["source", "manifest", *base]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["resource"] == "EX"
