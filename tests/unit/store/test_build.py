"""Canonical store and deterministic build tests (S1-02, gate G2)."""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from lcbkg import cli
from lcbkg.contracts.build import BuildConfig, BuildManifest
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.store.build import BuildError, build, load_config
from lcbkg.store.canonical import (
    MANIFEST_FILE,
    RUN_FILE,
    StoreIntegrityError,
    load_store,
    verify_store,
)
from lcbkg.validate.dataset import FILES, Dataset, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    target = tmp_path / "input"
    shutil.copytree(FIXTURES, target)
    (target / "invalid_cases.jsonl").unlink()
    return target


def _build(source: Path, out: Path, **kwargs: bool) -> BuildManifest:
    return build(BuildConfig(input=str(source), **kwargs), out)


def _store_bytes(store: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(store.iterdir()) if p.name != RUN_FILE}


def _canon(ds: Dataset) -> dict[str, list[str]]:
    return {
        t: sorted(json.dumps(canonical_dict(r), sort_keys=True) for r in ds.of(t)) for t in FILES
    }


def test_build_is_byte_deterministic(source: Path, tmp_path: Path) -> None:
    a = _build(source, tmp_path / "a")
    b = _build(source, tmp_path / "b")
    assert a == b
    assert _store_bytes(tmp_path / "a") == _store_bytes(tmp_path / "b")


def test_content_hash_ignores_input_order_and_formatting(source: Path, tmp_path: Path) -> None:
    baseline = _build(source, tmp_path / "a")
    rng = random.Random(0)
    for name in FILES.values():
        path = source / name
        if not path.exists():
            continue
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        rng.shuffle(rows)
        path.write_text("".join(json.dumps(r, indent=None) + "\n" for r in rows), "utf-8")
    shuffled = _build(source, tmp_path / "b")
    assert shuffled.content_hash == baseline.content_hash
    assert shuffled.inputs != baseline.inputs  # input bytes did change and are recorded


def test_store_round_trip_and_idempotence(source: Path, tmp_path: Path) -> None:
    first = _build(source, tmp_path / "a")
    original, _ = load_dataset(source)
    stored = load_store(tmp_path / "a")
    assert _canon(stored) == _canon(original)
    # A store is a valid input dataset: rebuilding from it is a fixed point.
    second = _build(tmp_path / "a", tmp_path / "b")
    assert second.content_hash == first.content_hash
    for name in FILES.values():
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_record_files_are_sorted_by_id(source: Path, tmp_path: Path) -> None:
    _build(source, tmp_path / "a")
    rows = (tmp_path / "a" / "assertions.jsonl").read_text("utf-8").splitlines()
    ids = [json.loads(r)["assertion_id"] for r in rows]
    assert ids == sorted(ids)


def test_quarantine_is_counted_and_does_not_change_content(source: Path, tmp_path: Path) -> None:
    clean = _build(source, tmp_path / "a")
    path = source / "entities.jsonl"
    path.write_text(path.read_text("utf-8") + "{bad json\n", "utf-8")
    dirty = _build(source, tmp_path / "b")
    assert dirty.content_hash == clean.content_hash
    entity = next(c for c in dirty.counts if c.record_type == "entity")
    assert (entity.input, entity.accepted, entity.quarantined) == (15, 14, 1)
    assert [(r.code, r.count) for r in dirty.reason_codes] == [("json_invalid", 1)]
    quarantine = (tmp_path / "b" / "quarantine.jsonl").read_text("utf-8").splitlines()
    assert json.loads(quarantine[0])["location"] == "entities.jsonl:15"


def test_release_mode_is_not_release_ready_for_synthetic(source: Path, tmp_path: Path) -> None:
    manifest = _build(source, tmp_path / "a", release=True)
    assert manifest.release_ready is False
    assert {r.code for r in manifest.reason_codes} >= {"synthetic_in_release"}


def test_release_ready_cannot_be_claimed_falsely(source: Path, tmp_path: Path) -> None:
    manifest = _build(source, tmp_path / "a")
    with pytest.raises(ValidationError, match="release_ready_unearned"):
        BuildManifest.model_validate({**manifest.model_dump(), "release_ready": True})


def test_verify_detects_tampering(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "a"
    _build(source, store)
    verify_store(store)
    path = store / "entities.jsonl"
    path.write_text(path.read_text("utf-8").replace("KIN1", "KIN2", 1), "utf-8")
    with pytest.raises(StoreIntegrityError, match="checksum mismatch"):
        load_store(store)


def test_verify_detects_content_hash_edit(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "a"
    _build(source, store)
    data = json.loads((store / MANIFEST_FILE).read_text("utf-8"))
    data["content_hash"] = "0" * 64
    (store / MANIFEST_FILE).write_text(json.dumps(data), "utf-8")
    with pytest.raises(StoreIntegrityError, match="content hash mismatch"):
        verify_store(store)


def test_verify_detects_missing_file(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "a"
    _build(source, store)
    (store / "graph.nt").unlink()
    with pytest.raises(StoreIntegrityError, match="missing store file"):
        verify_store(store)


def test_refuses_to_overwrite_foreign_directory(source: Path, tmp_path: Path) -> None:
    target = tmp_path / "precious"
    target.mkdir()
    (target / "notes.txt").write_text("keep me", "utf-8")
    with pytest.raises(BuildError, match="refusing to overwrite"):
        _build(source, target)
    assert (target / "notes.txt").read_text("utf-8") == "keep me"


def test_rebuild_replaces_previous_store(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "a"
    _build(source, store)
    (store / "graph.nt").unlink()
    _build(source, store, emit_rdf=False)
    assert not (store / "graph.nt").exists()
    assert not (tmp_path / "a.partial").exists()
    verify_store(store)


def test_load_config(tmp_path: Path) -> None:
    path = tmp_path / "c.toml"
    path.write_text('[build]\ninput = "x"\nrelease = true\n', "utf-8")
    assert load_config(path) == BuildConfig(input="x", release=True)
    path.write_text("[other]\n", "utf-8")
    with pytest.raises(BuildError, match=r"missing \[build\]"):
        load_config(path)
    path.write_text('[build]\ninput = "x"\nunknown = 1\n', "utf-8")
    with pytest.raises(ValidationError):
        load_config(path)


def test_cli_build_and_verify(
    source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "c.toml"
    config.write_text(f'[build]\ninput = "{source.as_posix()}"\n', "utf-8")
    out = tmp_path / "store"
    assert cli.main(["build", "--config", str(config), "--output", str(out)]) == 0
    assert "release_ready: False" in capsys.readouterr().out
    assert cli.main(["store", "verify", str(out)]) == 0
    args = ["build", "--config", str(config), "--output", str(out), "--require-release-ready"]
    assert cli.main(args) == 1
    assert cli.main(["store", "verify", str(tmp_path)]) == 1
    missing = tmp_path / "missing.toml"
    assert cli.main(["build", "--config", str(missing), "--output", str(out)]) == 2


# --- review follow-ups (S1-02 code review) ------------------------------------


def test_foreign_partial_directory_is_not_deleted(source: Path, tmp_path: Path) -> None:
    partial = tmp_path / "store.partial"
    partial.mkdir()
    (partial / "precious.txt").write_text("keep", "utf-8")
    with pytest.raises(BuildError, match="unrecognized directory"):
        _build(source, tmp_path / "store")
    assert (partial / "precious.txt").exists()


def test_store_with_foreign_files_is_not_replaced(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "store"
    _build(source, store)
    (store / "my_notes.txt").write_text("keep", "utf-8")
    with pytest.raises(BuildError, match="foreign files"):
        _build(source, store)
    assert (store / "my_notes.txt").exists()


@pytest.mark.parametrize("kind", ["file", "symlink", "input"])
def test_unsafe_output_locations_refused(source: Path, tmp_path: Path, kind: str) -> None:
    if kind == "file":
        target = tmp_path / "out"
        target.write_text("x", "utf-8")
    elif kind == "symlink":
        real = tmp_path / "real"
        real.mkdir()
        target = tmp_path / "link"
        target.symlink_to(real)
    else:
        target = source
    with pytest.raises(BuildError):
        _build(source, target)


def test_failed_swap_restores_previous_store(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    first = _build(source, store)
    before = _store_bytes(store)
    real_rename = Path.rename

    def flaky_rename(self: Path, target: Path) -> Path:
        if self.name.endswith(".partial"):
            raise OSError("simulated lock during sync")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", flaky_rename)
    with pytest.raises(OSError, match="simulated lock"):
        _build(source, store)
    monkeypatch.undo()
    assert _store_bytes(store) == before
    assert verify_store(store).content_hash == first.content_hash
    assert not (tmp_path / "store.partial").exists()
    assert not (tmp_path / "store.old").exists()


@pytest.mark.parametrize(
    "mutation", ["drop_record_entry", "drop_quarantine_entry", "escape_path", "extra_file"]
)
def test_verify_requires_exact_file_set(source: Path, tmp_path: Path, mutation: str) -> None:
    store = tmp_path / "store"
    _build(source, store)
    data = json.loads((store / MANIFEST_FILE).read_text("utf-8"))
    if mutation == "drop_record_entry":
        data["outputs"] = [o for o in data["outputs"] if o["path"] != "entities.jsonl"]
    elif mutation == "drop_quarantine_entry":
        data["outputs"] = [o for o in data["outputs"] if o["path"] != "quarantine.jsonl"]
    elif mutation == "escape_path":
        data["outputs"][0]["path"] = "../../etc/hosts"
    else:
        (store / "extra.jsonl").write_text("", "utf-8")
    (store / MANIFEST_FILE).write_text(json.dumps(data), "utf-8")
    with pytest.raises(StoreIntegrityError):
        verify_store(store)


def test_verify_checks_counts(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "store"
    _build(source, store)
    data = json.loads((store / MANIFEST_FILE).read_text("utf-8"))
    for c in data["counts"]:
        if c["record_type"] == "entity":
            c["accepted"] += 5
            c["input"] += 5
    (store / MANIFEST_FILE).write_text(json.dumps(data), "utf-8")
    with pytest.raises(StoreIntegrityError, match="lines"):
        verify_store(store)


def test_duplicate_source_manifests_are_quarantined(source: Path, tmp_path: Path) -> None:
    path = source / "manifests.jsonl"
    row = json.loads(path.read_text("utf-8"))
    variant = {**row, "adapter_version": "9.9.9"}
    path.write_text(json.dumps(row) + "\n" + json.dumps(variant) + "\n", "utf-8")
    a = _build(source, tmp_path / "a")
    path.write_text(json.dumps(variant) + "\n" + json.dumps(row) + "\n", "utf-8")
    b = _build(source, tmp_path / "b")
    assert a.content_hash == b.content_hash
    assert [(r.code, r.count) for r in a.reason_codes] == [("duplicate_id", 2)]


def test_outputs_use_lf_only(source: Path, tmp_path: Path) -> None:
    store = tmp_path / "store"
    _build(source, store)
    for p in store.iterdir():
        assert b"\r" not in p.read_bytes(), p.name


def test_nan_input_is_rejected_not_nulled(source: Path, tmp_path: Path) -> None:
    path = source / "entities.jsonl"
    path.write_text(path.read_text("utf-8") + '{"entity_id": NaN}\n', "utf-8")
    _build(source, tmp_path / "a")
    rows = (tmp_path / "a" / "quarantine.jsonl").read_text("utf-8").splitlines()
    assert json.loads(rows[0])["reason_codes"] == ["json_invalid"]


def test_quarantine_raw_is_verbatim(source: Path, tmp_path: Path) -> None:
    path = source / "entities.jsonl"
    bad = {"entity_id": "example:x", "label": None, "synonyms": ["b", "a"]}
    path.write_text(path.read_text("utf-8") + json.dumps(bad) + "\n", "utf-8")
    _build(source, tmp_path / "a")
    row = json.loads((tmp_path / "a" / "quarantine.jsonl").read_text("utf-8").splitlines()[0])
    assert row["raw"] == bad  # nulls and list order preserved


def test_ignored_input_files_are_reported(source: Path, tmp_path: Path) -> None:
    (source / "stray.jsonl").write_text("{}\n", "utf-8")
    manifest = _build(source, tmp_path / "a")
    assert "ignored input file (not a record file): stray.jsonl" in manifest.warnings


def test_relative_and_absolute_input_give_same_content(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    absolute = _build(source, tmp_path / "a")
    monkeypatch.chdir(source.parent)
    relative = build(BuildConfig(input=source.name), tmp_path / "b")
    assert relative.content_hash == absolute.content_hash
    assert relative.config.input == "input"  # recorded as configured


def test_cli_invalid_config_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "c.toml"
    config.write_text('[build]\ninput = "x"\nbogus = 1\n', "utf-8")
    assert cli.main(["build", "--config", str(config), "--output", str(tmp_path / "o")]) == 2
    assert "build failed" in capsys.readouterr().err


# --- multi-input builds (S2-02d) ---------------------------------------------------------


def test_split_inputs_build_the_same_content(source: Path, tmp_path: Path) -> None:
    """Records split across several inputs yield the same accepted content and hash."""
    first, second = tmp_path / "part_a", tmp_path / "part_b"
    first.mkdir()
    second.mkdir()
    for index, name in enumerate(sorted(p.name for p in source.glob("*.jsonl"))):
        shutil.copy(source / name, (first if index % 2 else second) / name)
    single = _build(source, tmp_path / "single")
    multi = build(BuildConfig(inputs=(str(first), str(second))), tmp_path / "multi")
    assert multi.content_hash == single.content_hash
    assert {c.record_type: c.accepted for c in multi.counts} == {
        c.record_type: c.accepted for c in single.counts
    }
    assert all(f.path.startswith((str(first), str(second))) for f in multi.inputs)
    assert all("/" not in f.path for f in single.inputs)  # single-input manifests unchanged


def test_split_inputs_validate_across_inputs(source: Path, tmp_path: Path) -> None:
    """A reference resolved only by another input is not dangling; duplicates across
    inputs are caught and located by input."""
    first, second = tmp_path / "part_a", tmp_path / "part_b"
    shutil.copytree(source, first)
    second.mkdir()
    shutil.move(first / "entities.jsonl", second / "entities.jsonl")
    manifest = build(BuildConfig(inputs=(str(first), str(second))), tmp_path / "ok")
    assert manifest.reason_codes == ()
    shutil.copy(second / "entities.jsonl", first / "entities.jsonl")  # now duplicated
    build(BuildConfig(inputs=(str(first), str(second))), tmp_path / "dup")
    quarantine = (tmp_path / "dup" / "quarantine.jsonl").read_text("utf-8").splitlines()
    locations = {json.loads(line)["location"].split("/entities.jsonl")[0] for line in quarantine}
    assert locations >= {str(first), str(second)}


@pytest.mark.parametrize(
    "fields",
    [{}, {"input": "a", "inputs": ("b",)}, {"inputs": ("a", "a")}],
)
def test_build_config_needs_exactly_one_input_form(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        BuildConfig.model_validate(fields)


def test_single_input_manifest_config_keeps_its_shape(source: Path, tmp_path: Path) -> None:
    _build(source, tmp_path / "out")
    manifest = json.loads((tmp_path / "out" / MANIFEST_FILE).read_text("utf-8"))
    assert set(manifest["config"]) == {"input", "release", "emit_rdf", "shacl"}


@pytest.mark.parametrize("spelling", ["{d}/", "{d}/../{name}", "{d}/sub"])
def test_same_or_nested_input_directories_refused(
    source: Path, tmp_path: Path, spelling: str
) -> None:
    (source / "sub").mkdir()
    other = spelling.format(d=source, name=source.name)
    with pytest.raises(BuildError, match=r"same directory|nested"):
        build(BuildConfig(inputs=(str(source), other)), tmp_path / "out")


def test_rows_split_within_record_files_build_the_same_content(
    source: Path, tmp_path: Path
) -> None:
    first, second = tmp_path / "rows_a", tmp_path / "rows_b"
    first.mkdir()
    second.mkdir()
    for path in source.glob("*.jsonl"):
        lines = path.read_text("utf-8").splitlines(keepends=True)
        (first / path.name).write_text("".join(lines[0::2]), encoding="utf-8")
        (second / path.name).write_text("".join(lines[1::2]), encoding="utf-8")
    single = _build(source, tmp_path / "single")
    multi = build(BuildConfig(inputs=(str(first), str(second))), tmp_path / "multi")
    assert multi.content_hash == single.content_hash


# --- release policy with a reviewed expected quarantine (S2-05, ADR 0014) ----------------

EXPECTED = {"json_invalid": "test justification: malformed line kept out on purpose"}


def _dirty(source: Path) -> None:
    path = source / "entities.jsonl"
    path.write_text(path.read_text("utf-8") + "{bad json\n", "utf-8")


def _claim(manifest: BuildManifest, **changes: object) -> dict[str, object]:
    data = manifest.model_dump()
    config = {**data["config"], **changes.pop("config", {})}  # type: ignore[dict-item]
    return {**data, "config": config, **changes}


def test_unexpected_codes_are_recorded(source: Path, tmp_path: Path) -> None:
    _dirty(source)
    plain = _build(source, tmp_path / "a")  # no expected list: field not written (old format)
    assert plain.unexpected_reason_codes is None
    assert [(r.code, r.count) for r in plain.unexpected_codes()] == [("json_invalid", 1)]
    expected = build(BuildConfig(input=str(source), expected_quarantine=EXPECTED), tmp_path / "b")
    assert expected.unexpected_reason_codes == ()
    assert expected.unexpected_codes() == ()
    assert expected.config.expected_quarantine == EXPECTED


def test_expected_only_quarantine_can_be_release_ready(source: Path, tmp_path: Path) -> None:
    _dirty(source)
    manifest = build(BuildConfig(input=str(source), expected_quarantine=EXPECTED), tmp_path / "a")
    claim = _claim(manifest, config={"release": True}, shacl_conforms=True, release_ready=True)
    assert BuildManifest.model_validate(claim).release_ready is True


@pytest.mark.parametrize(
    "changes",
    [
        {"config": {"release": True}, "shacl_conforms": None},  # SHACL not run
        {"config": {"release": True}, "shacl_conforms": False},  # SHACL failed
        {"config": {"release": False}, "shacl_conforms": True},  # not release mode
    ],
)
def test_expected_quarantine_still_needs_release_and_shacl(
    source: Path, tmp_path: Path, changes: dict[str, object]
) -> None:
    _dirty(source)
    manifest = build(BuildConfig(input=str(source), expected_quarantine=EXPECTED), tmp_path / "a")
    with pytest.raises(ValidationError, match="release_ready_unearned"):
        BuildManifest.model_validate(_claim(manifest, release_ready=True, **changes))


def test_unexpected_code_blocks_release(source: Path, tmp_path: Path) -> None:
    _dirty(source)
    manifest = _build(source, tmp_path / "a")  # json_invalid not expected (old behaviour)
    claim = _claim(manifest, config={"release": True}, shacl_conforms=True, release_ready=True)
    with pytest.raises(ValidationError, match="release_ready_unearned"):
        BuildManifest.model_validate(claim)


def test_unexpected_codes_cannot_be_forged(source: Path, tmp_path: Path) -> None:
    _dirty(source)
    manifest = _build(source, tmp_path / "a")
    with pytest.raises(ValidationError, match="unexpected_reason_codes"):
        BuildManifest.model_validate(_claim(manifest, unexpected_reason_codes=()))


def test_expected_quarantine_needs_justification() -> None:
    with pytest.raises(ValidationError):
        BuildConfig(input="x", expected_quarantine={"secondary_id_shared": ""})


def test_manifests_without_expected_quarantine_keep_their_bytes(
    source: Path, tmp_path: Path
) -> None:
    manifest = _build(source, tmp_path / "a")
    text = (tmp_path / "a" / MANIFEST_FILE).read_text("utf-8")
    assert "expected_quarantine" not in text and "unexpected_reason_codes" not in text
    assert "expected_quarantine" not in canonical_dict(manifest.config)


def test_pre_adr_0014_manifests_with_quarantine_still_load(source: Path, tmp_path: Path) -> None:
    """Regression: stores written before ADR 0014 have no unexpected_reason_codes field."""
    _dirty(source)
    _build(source, tmp_path / "a")
    path = tmp_path / "a" / MANIFEST_FILE
    data = json.loads(path.read_text("utf-8"))
    assert data["reason_codes"] and "unexpected_reason_codes" not in data
    assert BuildManifest.model_validate(data).unexpected_codes()
    load_store(tmp_path / "a")  # verify_store reads the manifest


def test_code_version_is_captured_when_the_build_starts(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the manifest must name the code that ran, not the checkout at the end."""
    import lcbkg.store.build as build_module
    from lcbkg.contracts.build import CodeVersion

    state = {"checkout": "at-start"}
    real_load = build_module._load_inputs

    def load_then_change_checkout(*args, **kwargs):  # type: ignore[no-untyped-def]
        result = real_load(*args, **kwargs)
        state["checkout"] = "changed-mid-build"  # e.g. a commit while a long build runs
        return result

    monkeypatch.setattr(build_module, "_load_inputs", load_then_change_checkout)
    monkeypatch.setattr(
        build_module, "code_version", lambda: CodeVersion(package_version=state["checkout"])
    )
    manifest = _build(source, tmp_path / "a")
    assert manifest.code.package_version == "at-start"
