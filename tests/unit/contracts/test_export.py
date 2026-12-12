"""Generated contract artifacts: drift check, JSON round trip and CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from lcbkg import cli
from lcbkg.contracts import RECORD_TYPES, SCHEMA_VERSION
from lcbkg.contracts.export import expected_files, export, schema_relpath

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_committed_artifacts_are_up_to_date() -> None:
    stale = export(REPO_ROOT, check=True)
    assert stale == [], f"run `uv run lcbkg schema export`; stale: {stale}"


def test_every_record_type_has_a_schema_with_closed_properties() -> None:
    files = expected_files()
    for name in RECORD_TYPES:
        schema = json.loads(files[schema_relpath(name)])
        assert schema["$id"] == f"urn:lcbkg:schema:{SCHEMA_VERSION}:{name}"
        assert schema["additionalProperties"] is False
        assert "schema_version" in schema["required"]


def test_generation_is_deterministic() -> None:
    assert expected_files() == expected_files()


@pytest.mark.parametrize(
    ("name", "fixture"),
    [
        ("entity", "entity_data"),
        ("assertion", "assertion_data"),
        ("evidence", "evidence_data"),
        ("reaction_event", "reaction_data"),
        ("mapping", "mapping_data"),
        ("source_manifest", "manifest_data"),
        ("model_assumption", "assumption_data"),
    ],
)
def test_json_round_trip_is_lossless(
    name: str, fixture: str, request: pytest.FixtureRequest
) -> None:
    model = RECORD_TYPES[name]
    original = model.model_validate(request.getfixturevalue(fixture))
    dumped = original.model_dump_json()
    restored = model.model_validate_json(dumped)
    assert restored == original
    assert restored.model_dump_json() == dumped


def test_export_writes_and_check_detects_drift(tmp_path: Path) -> None:
    assert export(tmp_path, check=True)  # empty dir is stale
    written = export(tmp_path)
    assert len(written) == len(expected_files())
    assert export(tmp_path, check=True) == []
    target = tmp_path / schema_relpath("entity")
    target.write_text("{}\n", encoding="utf-8")
    assert export(tmp_path, check=True) == [schema_relpath("entity")]


def test_cli_schema_export_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["schema", "export", "--root", str(tmp_path), "--check"]) == 1
    assert cli.main(["schema", "export", "--root", str(tmp_path)]) == 0
    assert cli.main(["schema", "export", "--root", str(tmp_path), "--check"]) == 0
    assert "up to date" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "fixture"),
    [
        ("entity", "entity_data"),
        ("assertion", "assertion_data"),
        ("evidence", "evidence_data"),
        ("reaction_event", "reaction_data"),
        ("mapping", "mapping_data"),
        ("source_manifest", "manifest_data"),
        ("model_assumption", "assumption_data"),
    ],
)
def test_exported_json_schema_agrees_on_structure(
    name: str, fixture: str, request: pytest.FixtureRequest
) -> None:
    """Exported JSON Schema accepts valid records and rejects structural violations.

    Cross-field invariants (e.g. evidence required for curated assertions) are enforced by
    the Pydantic models only; JSON Schema covers structure, types, enums and patterns.
    """
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(expected_files()[schema_relpath(name)])
    validator = jsonschema.Draft202012Validator(schema)
    data: dict[str, Any] = request.getfixturevalue(fixture)
    record = RECORD_TYPES[name].model_validate(data)
    assert list(validator.iter_errors(record.model_dump(mode="json"))) == []
    assert list(validator.iter_errors({**data, "unexpected_field": 1}))
    assert list(validator.iter_errors({**data, "schema_version": "9.9.9"}))
