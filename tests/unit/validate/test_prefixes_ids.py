"""Prefix registry, canonical form and minted identifier tests (S1-01)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lcbkg.contracts import Assertion, Entity, Evidence
from lcbkg.contracts.canonical import canonical_dict, canonical_json, content_hash
from lcbkg.normalize.ids import is_minted, mint_id, with_minted_id
from lcbkg.validate.prefixes import DEFAULT_DIR, PrefixRegistry

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"


@pytest.fixture(scope="module")
def registry() -> PrefixRegistry:
    return PrefixRegistry.load()


def _first(name: str) -> dict[str, object]:
    line = (FIXTURES / name).read_text(encoding="utf-8").splitlines()[0]
    data: dict[str, object] = json.loads(line)
    return data


# --- prefix registry ----------------------------------------------------------


@pytest.mark.parametrize(
    "curie",
    [
        "GO:0005829",
        "NCBITaxon:9606",
        "uniprot:P12345",
        "CHEBI:15422",
        "example:x",
        "reactome:R-HSA-109581",
        "iuphar.ligand:1755",  # Reactome GtoP ligands (S2-04a)
        "mirbase:MI0000001",  # Reactome miRNAs (S2-04a)
    ],
)
def test_valid_curies(registry: PrefixRegistry, curie: str) -> None:
    assert registry.check(curie) is None


@pytest.mark.parametrize(
    ("curie", "code"),
    [
        ("FOO:1", "unknown_prefix"),
        ("UniProtKB:P12345", "noncanonical_prefix"),
        ("go:0005829", "noncanonical_prefix"),
        ("PMID:123", "noncanonical_prefix"),
        ("GO:123", "local_id_pattern_mismatch"),
        ("NCBITaxon:9606x", "local_id_pattern_mismatch"),  # fullmatch, not prefix match
        ("lcbkg:a-123", "local_id_pattern_mismatch"),
        ("nocolon", "curie_malformed"),
    ],
)
def test_invalid_curies(registry: PrefixRegistry, curie: str, code: str) -> None:
    issue = registry.check(curie)
    assert issue is not None and issue.code == code


def test_example_prefix_not_releasable(registry: PrefixRegistry) -> None:
    issue = registry.check("example:x", release=True)
    assert issue is not None and issue.code == "prefix_not_releasable"
    assert registry.check("GO:0005829", release=True) is None


@pytest.mark.parametrize("curie", ["GO:0005829", "NCBITaxon:10116", "example:a-b", "pubmed:1"])
def test_expand_contract_round_trip(registry: PrefixRegistry, curie: str) -> None:
    assert registry.contract(registry.expand(curie)) == curie


def test_registry_is_pinned_and_hash_matches_manifest() -> None:
    manifest = json.loads((DEFAULT_DIR / "manifest.jsonl").read_text(encoding="utf-8"))
    (entry,) = manifest["files"]
    data = (DEFAULT_DIR / entry["path"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == entry["sha256"]
    assert json.loads(data)["bioregistry_version"] == manifest["release"]


def test_registry_rejects_duplicate_prefix(registry: PrefixRegistry) -> None:
    go = registry.get("GO")
    assert go is not None
    with pytest.raises(ValueError, match="duplicate prefix"):
        PrefixRegistry([go, go], version="x")


# --- canonical form -------------------------------------------------------------


def test_canonical_json_is_compact_and_sorted() -> None:
    assert canonical_json({"b": 1, "a": [2, 1]}) == '{"a":[2,1],"b":1}'


def test_canonical_dict_sorts_lists_and_drops_unknowns() -> None:
    data = _first("assertions.jsonl")
    a = Assertion.model_validate({**data, "evidence_ids": ["example:e2", "example:e1"]})
    b = Assertion.model_validate({**data, "evidence_ids": ["example:e1", "example:e2"]})
    assert canonical_dict(a) == canonical_dict(b)
    assert "inference" not in canonical_dict(a)  # null omitted
    assert content_hash(a) == content_hash(b)


# --- minted identifiers ---------------------------------------------------------


def test_minted_id_is_deterministic_and_well_formed(registry: PrefixRegistry) -> None:
    record = Assertion.model_validate(_first("assertions.jsonl"))
    minted = mint_id(record)
    assert minted == mint_id(record)
    assert is_minted(minted)
    assert registry.check(minted) is None  # matches the lcbkg local-id pattern


def test_minted_id_ignores_evidence_but_not_context() -> None:
    data = _first("assertions.jsonl")
    base = Assertion.model_validate(data)
    more_evidence = Assertion.model_validate({**data, "evidence_ids": ["example:ev-002"]})
    other_context = Assertion.model_validate({**data, "context": {"taxon_id": "NCBITaxon:10116"}})
    assert mint_id(base) == mint_id(more_evidence)
    assert mint_id(base) != mint_id(other_context)


@pytest.mark.scientific
def test_minted_id_separates_epistemic_status() -> None:
    data = _first("assertions.jsonl")
    hypothesis = {**data, "evidence_ids": [], "qualifiers": {"epistemic_status": "hypothesis"}}
    curated = {**data, "qualifiers": {"epistemic_status": "imported_curated"}}
    assert mint_id(Assertion.model_validate(hypothesis)) != mint_id(
        Assertion.model_validate(curated)
    )


def test_minted_id_ignores_current_id_and_retrieval_date() -> None:
    data = _first("evidence.jsonl")
    a = Evidence.model_validate(data)
    b = Evidence.model_validate(
        {**data, "evidence_id": "example:other", "retrieval_date": "2027-01-01"}
    )
    assert mint_id(a) == mint_id(b)


def test_with_minted_id_and_entities_not_minted() -> None:
    record = with_minted_id(Assertion.model_validate(_first("assertions.jsonl")))
    assert record.assertion_id == mint_id(record)
    with pytest.raises(TypeError, match="upstream identifiers"):
        mint_id(Entity.model_validate(_first("entities.jsonl")))


# --- review follow-ups (S1-01 code review) ------------------------------------

SICI_DOI = "doi:10.1002/(SICI)1097-0258(19980815/30)17:15/16<1661::AID-SIM968>3.0.CO;2-2"


def test_iri_unsafe_curie_rejected(registry: PrefixRegistry) -> None:
    issue = registry.check(SICI_DOI)
    assert issue is not None and issue.code == "curie_malformed"
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match=r"string_pattern_mismatch|should match pattern"):
        Evidence.model_validate({**_first("evidence.jsonl"), "publication_ids": [SICI_DOI]})


def test_nested_uri_prefixes_rejected(registry: PrefixRegistry) -> None:
    from dataclasses import replace

    go = registry.get("GO")
    assert go is not None
    nested = replace(go, prefix="GOX", uri_prefix=go.uri_prefix + "X")
    with pytest.raises(ValueError, match="nested uri_prefix"):
        PrefixRegistry([go, nested], version="x")


@pytest.mark.parametrize(
    ("file", "field", "value"),
    [
        ("entities.jsonl", "synonyms", ["s", "s"]),
        ("entities.jsonl", "xrefs", ["example:x", "example:x"]),
        ("evidence.jsonl", "publication_ids", ["pubmed:1", "pubmed:1"]),
    ],
)
def test_duplicate_list_values_rejected(file: str, field: str, value: list[str]) -> None:
    from pydantic import ValidationError

    model = Entity if file == "entities.jsonl" else Evidence
    with pytest.raises(ValidationError) as exc:
        model.model_validate({**_first(file), field: value})
    assert "duplicate_value" in {e["type"] for e in exc.value.errors()}


def test_negative_zero_hashes_like_zero() -> None:
    data = _first("evidence.jsonl")
    pos = Evidence.model_validate({**data, "measurements": [{"quantity": "q", "value": 0.0}]})
    neg = Evidence.model_validate({**data, "measurements": [{"quantity": "q", "value": -0.0}]})
    assert content_hash(pos) == content_hash(neg)
    assert mint_id(pos) == mint_id(neg)
