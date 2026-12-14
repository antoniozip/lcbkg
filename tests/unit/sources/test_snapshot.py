"""Snapshot fetch/verify/manifest tests using file:// URLs (offline, S2-01a)."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

import pytest

from lcbkg import cli
from lcbkg.sources.snapshot import (
    SnapshotError,
    SourceConfig,
    build_manifest,
    fetch,
    load_source_config,
    read_verified_text,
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
    path = fetch(_config(upstream), raw, allow_file_url=True)
    assert path == raw / "ex" / "2099-01-01" / "ex.obo"
    assert not path.stat().st_mode & 0o222  # read-only
    assert (path.parent / "RETRIEVED_AT").read_text().strip().endswith("Z")
    assert (
        fetch(_config(upstream), raw, allow_file_url=True) == path
    )  # existing snapshot: verify only


def test_fetch_rejects_mismatching_download(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    with pytest.raises(SnapshotError, match="does not match pin"):
        fetch(_config(upstream, sha256="0" * 64), raw, allow_file_url=True)
    directory = snapshot_dir(_config(upstream), raw)
    assert list(directory.iterdir()) == []  # nothing kept, no .partial left


def test_verify_detects_tampering_and_wrong_version(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    path = fetch(_config(upstream), raw, allow_file_url=True)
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
    fetch(_config(upstream), raw, allow_file_url=True)
    manifest = build_manifest(_config(upstream), raw, "snapshot/test")
    assert manifest.release == "2099-01-01"
    assert manifest.snapshot_id.startswith("ex-2099-01-01-")
    assert manifest.files[0].sha256 == _config(upstream).sha256
    assert manifest.retrieval_timestamp.tzinfo is not None
    assert manifest.declared_version == "releases/2099-01-01"


def test_manifest_requires_retrieval_record(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    fetch(_config(upstream), raw, allow_file_url=True)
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


SIGNOR_CONFIGS = [
    "signor.toml",
    "signor_complexes.toml",
    "signor_families.toml",
    "signor_phenotypes.toml",
    "signor_stimuli.toml",
]


@pytest.mark.parametrize("name", SIGNOR_CONFIGS)
def test_signor_configs_load(name: str) -> None:
    config = load_source_config(REPO / "configs" / "sources" / name)
    assert config.license_id == "CC-BY-4.0"
    assert config.data_version is None  # TSV/CSV: no in-file version header
    assert config.url.startswith("https://signor.uniroma2.it/")
    if name == "signor.toml":
        assert (config.release, config.release_kind, config.post_form) == (
            "Oct2026",
            "official",
            None,
        )
    else:  # unversioned form downloads: dated snapshot label, never a release number
        assert config.release_kind == "dated_snapshot"
        assert config.post_form is not None and set(config.post_form) == {"submit"}


class _FakeResponse:
    def __init__(self, data: bytes, url: str) -> None:
        self._data, self._url = data, url

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def geturl(self) -> str:
        return self._url

    def read(self, size: int = -1) -> bytes:
        chunk, self._data = self._data, b""
        return chunk


PAYLOAD = b'"SIGNOR ID";"NAME"\nX;y\n'


def _post_config(**overrides: object) -> SourceConfig:
    fields: dict[str, object] = {
        "resource": "EX-list",
        "release": "snapshot-2099-01-01",
        "release_kind": "dated_snapshot",
        "url": "https://example.org/download.php",
        "post_form": {"submit": "Download list data"},
        "file_name": "list.csv",
        "sha256": hashlib.sha256(PAYLOAD).hexdigest(),
        "size_bytes": len(PAYLOAD),
    }
    return SourceConfig.model_validate({**fields, **overrides})


class _FakeOpener:
    def __init__(self, final_url: str | None = None) -> None:
        self.seen: list[urllib.request.Request] = []
        self.final_url = final_url

    def open(self, request: urllib.request.Request, timeout: int) -> _FakeResponse:
        self.seen.append(request)
        return _FakeResponse(PAYLOAD, self.final_url or request.full_url)


def test_post_form_fetch_and_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opener = _FakeOpener()
    monkeypatch.setattr("lcbkg.sources.snapshot._POST_OPENER", opener)
    config = _post_config()
    raw = tmp_path / "raw"
    path = fetch(config, raw)
    assert path.read_bytes() == PAYLOAD
    (request,) = opener.seen
    assert request.get_method() == "POST"
    assert request.data == b"submit=Download+list+data"
    assert request.get_header("Content-type") == "application/x-www-form-urlencoded"
    assert not (path.parent / "RESOLVED_URL").exists()
    manifest = build_manifest(config, raw, "snapshot/test")
    assert manifest.limitations == (
        "Retrieved by HTTP POST to https://example.org/download.php with URL-encoded "
        "form fields submit=Download+list+data.",
    )
    assert manifest.release is None  # a dated snapshot is not an official release
    assert manifest.snapshot_id.startswith("ex-list-snapshot-2099-01-01-")


def test_post_answered_from_another_url_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opener = _FakeOpener(final_url="https://example.org/elsewhere.csv")
    monkeypatch.setattr("lcbkg.sources.snapshot._POST_OPENER", opener)
    raw = tmp_path / "raw"
    with pytest.raises(SnapshotError, match="re-pin explicitly"):
        fetch(_post_config(), raw)
    directory = raw / "ex-list" / "snapshot-2099-01-01"
    assert not (directory / "list.csv").exists()
    assert not (directory / "RETRIEVED_AT").exists()


def test_post_redirect_handler_refuses() -> None:
    from lcbkg.sources.snapshot import _POST_OPENER, _RefuseRedirect

    installed = getattr(_POST_OPENER, "handlers", [])  # not in typeshed
    handlers = [h for h in installed if isinstance(h, _RefuseRedirect)]
    assert len(handlers) == 1
    request = urllib.request.Request("https://example.org/download.php", data=b"x=1")
    with pytest.raises(SnapshotError, match=r"redirected \(303\)"):
        handlers[0].redirect_request(request, None, 303, "See Other", {}, "https://x.org/y")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"release_kind": "official"}, "require release_kind"),
        ({"release": "2099-01-01"}, "snapshot-YYYY-MM-DD"),
        ({"release": "snapshot-latest"}, "snapshot-YYYY-MM-DD"),
    ],
)
def test_release_kind_validation(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _post_config(**overrides)


def test_get_fetch_sends_plain_request(
    upstream: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(upstream, url="https://example.org/ex.obo")
    methods: list[str] = []

    def fake_urlopen(request: object, timeout: int) -> _FakeResponse:
        methods.append(request.get_method())  # type: ignore[attr-defined]
        return _FakeResponse(upstream.read_bytes(), "https://example.org/ex.obo")

    monkeypatch.setattr("lcbkg.sources.snapshot.urllib.request.urlopen", fake_urlopen)
    fetch(config, tmp_path / "raw")
    assert methods == ["GET"]
    assert config.access_note() is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"post_form": {"submit": "x"}}, "requires an http"),  # file:// url
        ({"url": "https://example.org/x", "post_form": {}}, "non-empty"),
        ({"url": "https://example.org/x", "post_form": {"submit": ""}}, "non-empty"),
        ({"url": "https://example.org/x", "post_form": {"": "x"}}, "non-empty"),
    ],
)
def test_post_form_validation(upstream: Path, overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _config(upstream, **overrides)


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
    assert cli.main(["source", "fetch", *base]) == 2  # file:// needs opt-in
    assert cli.main(["source", "fetch", *base, "--allow-file-url"]) == 0
    assert cli.main(["source", "verify", *base]) == 0
    capsys.readouterr()
    assert cli.main(["source", "manifest", *base]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["resource"] == "EX"


# --- review follow-ups (S2-01a code review) ------------------------------------


def test_path_traversal_in_config_rejected(upstream: Path) -> None:
    from pydantic import ValidationError

    for field_name in ("release", "resource", "file_name"):
        with pytest.raises(ValidationError):
            _config(upstream, **{field_name: "../../tmp/x"})
    with pytest.raises(ValidationError):
        _config(upstream, release="..")


def test_file_url_requires_opt_in(upstream: Path, tmp_path: Path) -> None:
    with pytest.raises(SnapshotError, match="file://"):
        fetch(_config(upstream), tmp_path / "raw")


def test_target_without_retrieval_record_is_incomplete(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    path = fetch(_config(upstream), raw, allow_file_url=True)
    record = path.parent / "RETRIEVED_AT"
    record.unlink()
    with pytest.raises(SnapshotError, match="incomplete snapshot"):
        fetch(_config(upstream), raw, allow_file_url=True)


def test_stale_retrieval_record_blocks_refetch(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    path = fetch(_config(upstream), raw, allow_file_url=True)
    path.unlink()
    with pytest.raises(SnapshotError, match="stale RETRIEVED_AT"):
        fetch(_config(upstream), raw, allow_file_url=True)


def test_existing_lock_blocks_concurrent_fetch(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    directory = snapshot_dir(_config(upstream), raw)
    directory.mkdir(parents=True)
    (directory / ".fetch.lock").write_text("", encoding="utf-8")
    with pytest.raises(SnapshotError, match="another fetch"):
        fetch(_config(upstream), raw, allow_file_url=True)
    assert not (directory / "ex.obo").exists()


def test_publish_never_overwrites(upstream: Path, tmp_path: Path) -> None:
    from lcbkg.sources.snapshot import _publish

    target = tmp_path / "t"
    target.write_text("original", encoding="utf-8")
    tmp = tmp_path / "new"
    tmp.write_text("replacement", encoding="utf-8")
    with pytest.raises(FileExistsError):
        _publish(tmp, target)
    assert target.read_text(encoding="utf-8") == "original"
    assert not tmp.exists()


def test_oversized_or_missing_download_rejected(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    with pytest.raises(SnapshotError, match="exceeds pinned size"):
        fetch(_config(upstream, size_bytes=5), raw, allow_file_url=True)
    missing = tmp_path / "nope.obo"
    with pytest.raises(OSError):
        fetch(
            _config(upstream, url=missing.as_uri(), release="2099-02-02"), raw, allow_file_url=True
        )


def test_symlinked_snapshot_rejected(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    directory = snapshot_dir(_config(upstream), raw)
    directory.mkdir(parents=True)
    (directory / "ex.obo").symlink_to(upstream)
    (directory / "RETRIEVED_AT").write_text("2099-01-01T00:00:00Z\n", encoding="utf-8")
    with pytest.raises(SnapshotError, match="symlink"):
        verify_snapshot(_config(upstream), raw)


def test_manifest_records_declared_version_structurally(upstream: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    fetch(_config(upstream), raw, allow_file_url=True)
    manifest = build_manifest(_config(upstream), raw, "snapshot/test")
    assert manifest.declared_version == "releases/2099-01-01"
    assert manifest.urls == (_config(upstream).url,)  # no redirect, no RESOLVED_URL


@pytest.mark.parametrize("division", ["human", "rodents"])
def test_uniprot_configs_load(division: str) -> None:
    config = load_source_config(REPO / "configs" / "sources" / f"uniprot_sprot_{division}.toml")
    assert (config.resource, config.release) == (f"UniProtKB-SwissProt-{division}", "2026_04")
    assert (config.compression, config.license_id, config.data_version) == (
        "gzip",
        "CC-BY-4.0",
        None,
    )
    assert config.file_name == f"uniprot_sprot_{division}.dat.gz"
    assert config.url.endswith("/taxonomic_divisions/" + config.file_name)


# --- zip archives (S2-04a: Reactome biopax.zip) ----------------------------------------


def _zip_config(path: Path, **overrides: object) -> SourceConfig:
    import hashlib

    data = path.read_bytes()
    fields: dict[str, object] = {
        "resource": "ZipSource",
        "release": "1",
        "url": path.as_uri(),
        "file_name": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "compression": "zip",
    }
    return SourceConfig.model_validate(fields | overrides)


def _make_zip(path: Path, members: dict[str, bytes]) -> Path:
    import zipfile

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return path


def test_zip_snapshot_fetches_and_verifies(tmp_path: Path) -> None:
    source = _make_zip(tmp_path / "a.zip", {"x.owl": b"<rdf/>", "y.owl": b"<rdf/>"})
    config = _zip_config(source)
    raw = tmp_path / "raw"
    fetch(config, raw, allow_file_url=True)
    assert verify_snapshot(config, raw).name == "a.zip"


def test_zip_with_corrupt_member_fails_verification(tmp_path: Path) -> None:
    import random

    rng = random.Random(1)
    payload = bytes(rng.randrange(256) for _ in range(4000))  # incompressible
    source = _make_zip(tmp_path / "a.zip", {"x.owl": payload})
    data = bytearray(source.read_bytes())
    data[1000] ^= 0xFF  # inside the member data (header ~35 bytes); pin the damaged bytes
    source.write_bytes(bytes(data))
    with pytest.raises(SnapshotError, match="zip"):
        fetch(_zip_config(source), tmp_path / "raw", allow_file_url=True)


def test_zip_cannot_be_read_as_text(tmp_path: Path) -> None:
    source = _make_zip(tmp_path / "a.zip", {"x.owl": b"<rdf/>"})
    config = _zip_config(source)
    fetch(config, tmp_path / "raw", allow_file_url=True)
    with pytest.raises(SnapshotError, match="zip"):
        read_verified_text(config, tmp_path / "raw")
