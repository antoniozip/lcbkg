"""RO relation catalog tests on a synthetic RO-syntax fixture (S2-01c)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from lcbkg.contracts import RelationTerm
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.sources.obo import modifier_keys
from lcbkg.sources.ro import RelationCatalog, ResolutionError, RoResult, build_relation_catalog
from lcbkg.sources.snapshot import SourceConfig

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


@pytest.fixture(scope="module")
def result() -> RoResult:
    data = FIXTURE.read_bytes()
    return build_relation_catalog(data.decode("utf-8"), ro_config(data))


def _by_id(res: RoResult) -> dict[str, RelationTerm]:
    return {r.relation_id: r for r in res.relations}


def test_accounting(result: RoResult) -> None:
    typedefs = result.coverage["typedefs"]
    assert typedefs == {"input": 18, "accepted": 11, "quarantined": 7, "obsolete": 1}
    assert result.coverage["not_imported_stanzas"] == {"Term": 1}
    assert len(result.relations) + typedefs["quarantined"] == typedefs["input"]


def test_quarantine_reasons(result: RoResult) -> None:
    reasons = sorted((q.record_id, q.reason_codes[0]) for q in result.quarantine)
    assert reasons == [
        ("RO:9999009", "unsupported_axiom_modifier"),
        ("RO:9999010", "invalid_boolean"),
        ("RO:9999011", "duplicate_relation_id"),
        ("RO:9999011", "duplicate_relation_id"),
        ("RO:9999014", "invalid_boolean"),
        ("RO:9999016", "unsupported_axiom_modifier"),  # modifier on a non-reference tag
        ("bare_id", "invalid_relation_id"),
    ]
    assert result.quarantined_labels["clash test"] == ["RO:9999014"]
    assert result.quarantined_labels["twice"] == ["RO:9999011"]
    assert all(q.location.startswith("ro.obo:") for q in result.quarantine)


def test_fields_copied_verbatim(result: RoResult) -> None:
    rel = _by_id(result)
    positive = rel["RO:9999002"]
    assert positive.label == "positive test"
    assert positive.definition == "Synthetic positive child."
    assert positive.synonyms == ("pos test",)  # EXACT only
    assert positive.parent_ids == ("RO:9999001",)
    assert positive.domain_ids == ("BFO:0000040",)
    assert positive.source.raw_record_pointer == "ro.obo:16"
    assert rel["RO:9999001"].transitive and not rel["RO:9999002"].transitive
    assert rel["RO:9999004"].symmetric
    assert rel["RO:9999003"].inverse_ids == ("RO:9999099",)
    assert rel["RO:9999005"].obsolete and rel["RO:9999005"].replaced_by == ("RO:9999002",)
    assert rel["RO:9999008"].definition is None


def test_coverage_reports(result: RoResult) -> None:
    cov = result.coverage
    assert cov["synonym_scopes"] == {"EXACT": 1, "RELATED": 1}
    assert cov["axiom_annotations_not_imported"] == {"def": 1, "domain": 1}
    assert cov["ambiguous_labels"] == {"shared label": ["RO:9999006", "RO:9999007"]}
    assert cov["references_outside_catalog"]["inverse_ids"] == 1
    assert cov["id_prefixes"] == {"ENVO": 1, "RO": 10}
    assert cov["data_version"] == "releases/2099-01-01"


def test_catalog_lookup(result: RoResult) -> None:
    catalog = RelationCatalog(result.relations, result.quarantined_labels)
    assert catalog.by_label("positive test").relation_id == "RO:9999002"
    assert catalog.by_label("escaped, label").relation_id == "RO:9999015"  # unescaped
    assert catalog.ancestors("RO:9999002") == {"RO:9999001"}
    assert catalog.ancestors("RO:unknown") == set()
    for label, code in (
        ("pos test", "unknown_label"),  # synonyms never resolve
        ("Positive Test", "unknown_label"),  # case-sensitive
        ("obsolete test", "obsolete_relation"),
        ("shared label", "ambiguous_label"),
        ("clash test", "label_in_quarantined_typedef"),
        ("restricted test", "label_in_quarantined_typedef"),
    ):
        with pytest.raises(ResolutionError) as exc:
            catalog.by_label(label)
        assert exc.value.code == code


def test_quarantined_labels_only_block_when_given(result: RoResult) -> None:
    assert RelationCatalog(result.relations).by_label("clash test").relation_id == "RO:9999013"


def test_catalog_rejects_duplicate_ids(result: RoResult) -> None:
    with pytest.raises(ValueError, match="duplicate"):
        RelationCatalog([result.relations[0], result.relations[0]])


def test_ancestors_cycle_safe() -> None:
    def term(rid: str, parent: str) -> RelationTerm:
        source = SourceRecordRef(source_name="RO", source_version="x", record_id=rid)
        return RelationTerm(
            schema_version=SCHEMA_VERSION,
            relation_id=rid,
            label=rid,
            parent_ids=(parent,),
            source=source,
        )

    catalog = RelationCatalog([term("RO:1", "RO:2"), term("RO:2", "RO:1")])
    assert catalog.ancestors("RO:1") == {"RO:2"}


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"replaced_by": ("RO:2",)}, "replacement_on_active_entity"),
        ({"parent_ids": ("RO:1",)}, "self_axiom"),
        ({"symmetric": True, "asymmetric": True}, "symmetric_and_asymmetric"),
    ],
)
def test_relation_term_invariants(fields: dict[str, object], code: str) -> None:
    source = SourceRecordRef(source_name="RO", source_version="x", record_id="RO:1")
    with pytest.raises(ValidationError) as exc:
        RelationTerm(
            schema_version=SCHEMA_VERSION,
            relation_id="RO:1",
            label="x",
            source=source,
            **fields,  # type: ignore[arg-type]
        )
    assert exc.value.errors()[0]["type"] == code


def test_modifier_keys() -> None:
    assert modifier_keys('IAO:0000116="a, b", comment="c"') == ["IAO:0000116", "comment"]
    with pytest.raises(ValueError, match="key=value"):
        modifier_keys("novalue")


def test_semantic_modifier_quarantines(result: RoResult) -> None:
    assert "RO:9999009" not in _by_id(result)
