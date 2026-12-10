"""Predicate registry resolution against a synthetic relation catalog (S2-01c)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from lcbkg import cli
from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.predicate import PredicateDefinition, PredicateRegistry
from lcbkg.contracts.vocab import Directness, PredicateFamily, VariableKind
from lcbkg.sources.predicates import (
    REGISTRY_FILE,
    SpecError,
    load_spec,
    resolve_predicates,
)
from lcbkg.sources.ro import RelationCatalog, build_relation_catalog
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "obo" / "ro_mini.obo"


def ro_config(data: bytes) -> SourceConfig:
    return SourceConfig(
        resource="RO",
        release="2099-01-01",
        url=FIXTURE.as_uri(),
        file_name="ro.obo",
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        data_version="releases/2099-01-01",
    )


HEADER = '[spec]\nversion = "0.1.0"\nsource_config = "../../configs/sources/ro.toml"\n'
POSITIVE = """
[[predicate]]
relation_label = "positive test"
family = "causal"
causal_sign = 1
implied_directness = "direct"
allowed_object_variables = ["activity"]
require_ancestor_labels = ["upstream test"]
domain_types = ["protein"]
range_types = ["protein"]
scope_note = "synthetic"
"""
SYMMETRIC = """
[[predicate]]
relation_label = "symmetric test"
family = "physical"
domain_types = ["protein"]
range_types = ["protein"]
"""


def _entry(label: str, **extra: str) -> str:
    lines = [
        "[[predicate]]",
        f'relation_label = "{label}"',
        'family = "physical"',
        'domain_types = ["protein"]',
        'range_types = ["protein"]',
    ]
    lines += [f"{k} = {v}" for k, v in extra.items()]
    return "\n" + "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def catalog() -> RelationCatalog:
    data = FIXTURE.read_bytes()
    result = build_relation_catalog(data.decode(), ro_config(data))
    return RelationCatalog(result.relations, result.quarantined_labels)


@pytest.fixture(scope="module")
def registry() -> PrefixRegistry:
    return PrefixRegistry.load()


def _spec(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "spec.toml"
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def test_resolves_ids_and_definitions_from_source(
    tmp_path: Path, catalog: RelationCatalog, registry: PrefixRegistry
) -> None:
    spec = load_spec(_spec(tmp_path, POSITIVE + SYMMETRIC))
    defs = {d.label: d for d in resolve_predicates(spec, catalog, registry)}
    positive = defs["positive test"]
    assert positive.predicate_id == "RO:9999002"
    assert positive.definition == "Synthetic positive child."
    assert positive.definition_source is not None
    assert positive.definition_source.raw_record_pointer == "ro.obo:16"
    assert positive.causal_sign == 1
    assert positive.implied_directness is Directness.DIRECT
    assert positive.allowed_object_variables == (VariableKind.ACTIVITY,)
    assert positive.scope_note == "synthetic"
    assert defs["symmetric test"].symmetric  # characteristics copied from the source
    assert defs["symmetric test"].family is PredicateFamily.PHYSICAL


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (_entry("no such relation"), "unknown_label"),
        (_entry("pos test"), "unknown_label"),
        (_entry("obsolete test"), "obsolete_relation"),
        (_entry("clash test"), "label_in_quarantined_typedef"),
        (_entry("shared label"), "ambiguous_label"),
        (_entry("undefined test"), "missing_definition"),
        (_entry("foreign test"), "unregistered_prefix"),
        (_entry("negative test", require_ancestor_labels='["positive test"]'), "ancestor_mismatch"),
        (_entry("symmetric test", causal_sign="1"), "invalid_definition"),
    ],
)
def test_resolution_failures(
    tmp_path: Path, catalog: RelationCatalog, registry: PrefixRegistry, body: str, code: str
) -> None:
    spec = load_spec(_spec(tmp_path, POSITIVE + body))
    with pytest.raises(SpecError) as exc:
        resolve_predicates(spec, catalog, registry)
    assert len(exc.value.problems) == 1
    assert f": {code}: " in exc.value.problems[0]


def test_all_problems_reported_together(
    tmp_path: Path, catalog: RelationCatalog, registry: PrefixRegistry
) -> None:
    spec = load_spec(_spec(tmp_path, _entry("no such relation") + _entry("obsolete test")))
    with pytest.raises(SpecError) as exc:
        resolve_predicates(spec, catalog, registry)
    assert len(exc.value.problems) == 2


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (HEADER, "no predicates"),
        (HEADER + POSITIVE + POSITIVE, "duplicate relation_label"),
        (HEADER + _entry("positive test", predicate_id='"RO:1"'), "predicate #1"),
        (HEADER + "[other]\n" + POSITIVE, "unknown top-level keys"),
        (POSITIVE, r"\[spec\]"),
    ],
)
def test_spec_errors(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "spec.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SpecError, match=message):
        load_spec(path)


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        (
            {"family": "physical", "implied_directness": "direct"},
            "implied_qualifier_on_noncausal_predicate",
        ),
        (
            {"family": "physical", "allowed_object_variables": ["activity"]},
            "implied_qualifier_on_noncausal_predicate",
        ),
        ({"family": "causal", "implied_directness": "unknown"}, "implied_directness_unknown"),
    ],
)
def test_predicate_definition_invariants(fields: dict[str, object], code: str) -> None:
    base = {
        "schema_version": SCHEMA_VERSION,
        "predicate_id": "RO:1",
        "label": "x",
        "definition": "x",
        "domain_types": ["protein"],
        "range_types": ["protein"],
    }
    with pytest.raises(ValidationError) as exc:
        PredicateDefinition.model_validate(base | fields)
    assert exc.value.errors()[0]["type"] == code


def _cli_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> Path:
    data = FIXTURE.read_bytes()
    (tmp_path / "configs" / "sources").mkdir(parents=True)
    (tmp_path / "configs" / "sources" / "ro.toml").write_text(
        "[source]\n"
        'resource = "RO"\nrelease = "2099-01-01"\n'
        f'url = "{FIXTURE.as_uri()}"\nfile_name = "ro.obo"\n'
        f'sha256 = "{hashlib.sha256(data).hexdigest()}"\nsize_bytes = {len(data)}\n'
        'data_version = "releases/2099-01-01"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    assert (
        cli.main(["source", "fetch", "--config", "configs/sources/ro.toml", "--allow-file-url"])
        == 0
    )
    spec = tmp_path / "ontologies" / "predicates" / "spec.toml"
    spec.parent.mkdir(parents=True)
    spec.write_text(HEADER + body, encoding="utf-8")
    return spec


def test_cli_resolve_write_and_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = _cli_repo(tmp_path, monkeypatch, POSITIVE + SYMMETRIC)
    args = ["predicates", "resolve", "--spec", str(spec)]
    assert cli.main([*args, "--check"]) == 1  # nothing written yet
    assert cli.main(args) == 0
    registry_file = spec.parent / REGISTRY_FILE
    first = registry_file.read_bytes()
    assert PredicateRegistry.load(registry_file).get("RO:9999002") is not None
    manifest = json.loads((spec.parent / "manifest.jsonl").read_text("utf-8"))
    assert manifest["resource"] == "RO" and manifest["declared_version"] == "releases/2099-01-01"
    assert "retrieval_timestamp" not in manifest  # registry depends only on the pinned bytes
    assert cli.main([*args, "--check"]) == 0
    # A re-fetch of the same pinned bytes (new retrieval time) does not make it stale.
    [stamp] = list(tmp_path.glob("data/raw/*/*/RETRIEVED_AT"))
    stamp.chmod(0o644)
    stamp.write_text("2100-01-01T00:00:00Z\n", encoding="utf-8")
    assert cli.main([*args, "--check"]) == 0
    assert cli.main(args) == 0
    assert registry_file.read_bytes() == first  # deterministic
    assert not list(spec.parent.glob(".*.tmp"))  # staged files renamed into place
    registry_file.write_text("", encoding="utf-8")
    capsys.readouterr()
    assert cli.main([*args, "--check"]) == 1
    assert "out of date" in capsys.readouterr().err


def test_cli_resolve_reports_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = _cli_repo(tmp_path, monkeypatch, _entry("no such relation"))
    assert cli.main(["predicates", "resolve", "--spec", str(spec)]) == 1
    err = capsys.readouterr().err
    assert "unknown_label" in err
    assert not (spec.parent / REGISTRY_FILE).exists()


def test_cli_normalize_ro_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _cli_repo(tmp_path, monkeypatch, POSITIVE)
    out = tmp_path / "ro_out"
    code = cli.main(
        ["source", "normalize", "--config", "configs/sources/ro.toml", "--output", str(out)]
    )
    assert code == 1  # fixture has quarantined typedefs
    assert "accepted: 11" in capsys.readouterr().out
    lines = (out / "relation_terms.jsonl").read_text("utf-8").splitlines()
    ids = [json.loads(line)["relation_id"] for line in lines]
    assert ids == sorted(ids) and len(ids) == 11
    assert len((out / "adapter_quarantine.jsonl").read_text("utf-8").splitlines()) == 7
