"""SIGNOR adapter tests on synthetic fixtures (S2-02c).

Fixture rows are named SIGNOR-X<n>; see tests/fixtures/signor/README.md.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

from lcbkg.contracts import Assertion, Entity, MappingRecord, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import (
    Directness,
    EntityType,
    MappingMethod,
    MappingRelation,
    OntologicalLevel,
    Redistribution,
)
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.query.context import ContextMode, ContextQuery
from lcbkg.sources.output import write_dataset
from lcbkg.sources.signor import SignorResult, SignorSnapshot, normalize_signor
from lcbkg.sources.signor_entities import Identity, read_entity_list
from lcbkg.sources.signor_map import EffectMapError, load_effect_map
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "tests" / "fixtures" / "signor"
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
EFFECTS = REPO / "ontologies" / "mappings" / "signor_effects.toml"
HUMAN, MOUSE = "NCBITaxon:9606", "NCBITaxon:10090"


def _snapshot(name: str, resource: str, release: str) -> SignorSnapshot:
    data = (FIXTURES / name).read_bytes()
    kind = "dated_snapshot" if release.startswith("snapshot-") else "official"
    config = SourceConfig(
        resource=resource,
        release=release,
        release_kind=kind,
        url=(FIXTURES / name).as_uri(),
        file_name=name,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        license_id="CC-BY-4.0",
    )
    manifest = SourceManifest(
        schema_version=SCHEMA_VERSION,
        resource=resource,
        release=release if kind == "official" else None,
        snapshot_id=f"{resource.lower()}-{release}-{config.sha256[:12]}",
        retrieval_timestamp=dt.datetime(2099, 1, 2, tzinfo=dt.UTC),
        urls=(config.url,),
        files=(FileChecksum(path=name, sha256=config.sha256, size_bytes=len(data)),),
        license=LicenseInfo(license_id="CC-BY-4.0", redistribution=Redistribution.PERMITTED),
        adapter_version="signor-tsv/test",
    )
    return SignorSnapshot(config, manifest, data.decode("utf-8"))


def _protein(curie: str, taxon: str, kind: EntityType = EntityType.PROTEIN) -> Entity:
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=kind,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=taxon,
        label=f"synthetic {curie}",
        sources=(SourceRecordRef(source_name="synthetic", source_version="0", record_id=curie),),
    )


def _secondary(subject: str, secondary: str) -> MappingRecord:
    return MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id=f"example:sec-{subject.partition(':')[2]}-{secondary.partition(':')[2]}",
        subject_id=subject,
        relation=MappingRelation.EXACT,
        object_id=secondary,
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="synthetic",
        source=SourceRecordRef(source_name="synthetic", source_version="0", record_id=subject),
    )


IDENTITY_ENTITIES = [
    _protein("uniprot:Q9ZZZ1", HUMAN),
    _protein("uniprot:Q9ZZZ7", HUMAN),
    _protein("uniprot.isoform:Q9ZZZ1-2", HUMAN, EntityType.PROTEIN_ISOFORM),
    _protein("uniprot:P9ZZZ6", MOUSE),
]
IDENTITY_MAPPINGS = [
    _secondary("uniprot:Q9ZZZ1", "uniprot:Q9ZZZ2"),
    _secondary("uniprot:Q9ZZZ1", "uniprot:Q9ZZZ3"),
    _secondary("uniprot:P9ZZZ6", "uniprot:Q9ZZZ3"),  # demerged across species: ambiguous
]


@pytest.fixture(scope="module")
def predicates() -> PredicateRegistry:
    return PredicateRegistry.load(PREDICATES)


CHEM = frozenset({EntityType.CHEMICAL_ENTITY})


def _chem(curie: str) -> Entity:
    """A synthetic stand-in for a ChEBI dataset entity (S2-03b)."""
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=EntityType.CHEMICAL_ENTITY,
        ontological_level=OntologicalLevel.CLASS,
        label=f"synthetic {curie}",
        sources=(SourceRecordRef(source_name="synthetic", source_version="0", record_id=curie),),
    )


CHEMISTRY_ENTITIES = [_chem("CHEBI:15377"), _chem("CHEBI:15379"), _chem("CHEBI:15422")]


def _normalize(predicates: PredicateRegistry, chemistry: Identity | None = None) -> SignorResult:
    return normalize_signor(
        _snapshot("release_mini.tsv", "SIGNOR", "Oct2099"),
        _snapshot("complexes_mini.csv", "SIGNOR-complexes", "snapshot-2099-01-02"),
        _snapshot("phenotypes_mini.csv", "SIGNOR-phenotypes", "snapshot-2099-01-02"),
        _snapshot("families_mini.csv", "SIGNOR-families", "snapshot-2099-01-02"),
        identity=Identity.from_records(IDENTITY_ENTITIES, IDENTITY_MAPPINGS),
        chemistry=chemistry or Identity.from_records(CHEMISTRY_ENTITIES, [], entity_types=CHEM),
        effects=load_effect_map(EFFECTS, predicates),
        predicates=predicates,
        registry=PrefixRegistry.load(),
    )


@pytest.fixture(scope="module")
def result(predicates: PredicateRegistry) -> SignorResult:
    return _normalize(predicates)


def _label(predicates: PredicateRegistry, pid: str) -> str:
    definition = predicates.get(pid)
    assert definition is not None
    return definition.label


def _by_record(result: SignorResult) -> dict[str, Assertion]:
    """Release assertions keyed by the SIGNOR ids of their evidence."""
    evidence = {e.evidence_id: e.source.record_id for e in result.evidence}
    out = {}
    for a in result.assertions:
        for eid in a.evidence_ids:
            out[evidence[eid]] = a
    return out


def test_row_accounting_and_quarantine_reasons(result: SignorResult) -> None:
    assert result.coverage["rows"] == {"input": 32, "accepted": 15, "quarantined": 17}
    reasons = {
        q.raw["SIGNOR_ID"]: q.reason_codes
        for q in result.quarantine
        if q.record_type == "source_row"
    }
    assert reasons == {
        "SIGNOR-X9": ("source_inferred_without_premises",),
        "SIGNOR-X11": ("protein_chain_not_represented",),
        "SIGNOR-X12": ("unresolved_identifier",),
        "SIGNOR-X13": ("dangling_signor_entity",),
        "SIGNOR-X16": ("effect_not_mapped",),
        "SIGNOR-X17": ("invalid_taxon",),
        "SIGNOR-X20": ("ambiguous_secondary_accession",),
        "SIGNOR-X22": ("source_inferred_without_premises",),  # capitalized NOTES
        "SIGNOR-X23": ("predicate_range_violation",),  # 'activity' of a phenotype
        "SIGNOR-X25": ("no_faithful_predicate",),  # form complex, DIRECT = f
        "SIGNOR-X26": ("unsupported_identifier_database",),  # DrugBank chemical
        "SIGNOR-X27": ("signor_entity_quarantined",),  # listed complex without taxon
        "SIGNOR-X28": ("invalid_direct_value",),
        "SIGNOR-X30": ("signor_entity_quarantined",),  # family with mixed-taxon members
        "SIGNOR-X31": ("dangling_signor_entity",),  # family not in the families list
        "SIGNOR-X32": ("unsupported_identifier_database",),  # family id with DATABASE UNIPROT
        "SIGNOR-X33": ("signor_entity_quarantined",),  # family with conflicting list rows
    }


@pytest.mark.parametrize(
    ("record", "label", "sign", "directness", "variable", "taxon"),
    [
        ("SIGNOR-X1", "directly positively regulates activity of", 1, "direct", "activity", HUMAN),
        ("SIGNOR-X3", "regulates activity of", -1, "unknown", "activity", MOUSE),  # DIRECT = f
        ("SIGNOR-X4", "causally influences", -1, "unknown", None, HUMAN),  # phenotype
        ("SIGNOR-X5", "directly negatively regulates activity of", -1, "direct", "activity", None),
        (
            "SIGNOR-X6",
            "directly positively regulates quantity of",
            1,
            "direct",
            "concentration",
            None,
        ),
        ("SIGNOR-X7", "molecularly interacts with", None, "direct", None, HUMAN),  # form complex
        ("SIGNOR-X8", "causally influences", None, "direct", None, HUMAN),  # EFFECT unknown
        # by repression, DIRECT = t: acts on the transcript, so no protein-level directness
        ("SIGNOR-X14", "regulates quantity of", -1, "unknown", "abundance", HUMAN),
        (
            "SIGNOR-X24",
            "directly positively regulates quantity of",
            1,
            "direct",
            "abundance",
            HUMAN,
        ),  # stabilization acts on the protein itself
        ("SIGNOR-X15", "regulates quantity of", 1, "unknown", "abundance", HUMAN),
        ("SIGNOR-X18", "regulates activity of", 1, "unknown", "activity", HUMAN),  # DIRECT empty
    ],
)
def test_effect_mapping(
    result: SignorResult,
    predicates: PredicateRegistry,
    record: str,
    label: str,
    sign: int | None,
    directness: str,
    variable: str | None,
    taxon: str | None,
) -> None:
    a = _by_record(result)[record]
    q = a.qualifiers
    found = (_label(predicates, a.predicate_id), q.sign, q.directness.value)
    assert found == (label, sign, directness)
    assert (q.object_variable.value if q.object_variable else None) == variable
    assert a.context.taxon_id == taxon  # TAX_ID: -1/empty = unknown, never human
    assert q.directness is not Directness.INDIRECT  # never strengthened


def test_identical_claims_share_one_assertion_and_keep_all_evidence(result: SignorResult) -> None:
    rows = _by_record(result)
    assert rows["SIGNOR-X1"] is rows["SIGNOR-X2"]
    assert len(rows["SIGNOR-X1"].evidence_ids) == 2
    assert rows["SIGNOR-X3"] is not rows["SIGNOR-X1"]  # different sign/context: separate


def test_identifiers_resolve_through_identity(result: SignorResult) -> None:
    rows = _by_record(result)
    assert rows["SIGNOR-X18"].subject_id == "uniprot.isoform:Q9ZZZ1-2"
    assert rows["SIGNOR-X19"].subject_id == "uniprot:Q9ZZZ1"  # unique secondary -> primary
    assert result.coverage["resolved_via_secondary"] == {"Q9ZZZ2": 1}
    assert rows["SIGNOR-X21"].subject_id == "pubchem.compound:2244"
    assert rows["SIGNOR-X14"].subject_id == "rnacentral:URS0000000001_9606"
    assert result.coverage["rows_experimental_taxon_differs_from_entity_taxon"] == 1  # X3


def test_evidence_content(result: SignorResult) -> None:
    by_id = {e.source.record_id: e for e in result.evidence}
    x1 = by_id["SIGNOR-X1"]
    assert x1.source.source_version == "Oct2099"
    assert x1.source.raw_record_pointer == "release_mini.tsv:2"
    assert x1.publication_ids == ("pubmed:1001",)
    assert x1.supporting_text == "SYNA phosphorylates SYNB."
    annotations = {(a.name, a.value) for a in x1.source_annotations}
    assert {
        ("EFFECT", "up-regulates activity"),
        ("DIRECT", "t"),
        ("MECHANISM", "phosphorylation"),
        ("CELL_DATA", "BTO:0000007"),
        ("CELL_DATA", "BTO:0000567"),
    } <= annotations
    assert x1.context.cell_type_id is None  # BTO stays on evidence (user decision)
    assert set(by_id["SIGNOR-X15"].publication_ids) == {"ncbibook:NBK1234", "pubmed:1015"}
    assert by_id["SIGNOR-X14"].publication_ids == ()  # "Other": never invented
    assert x1.source_scores == ()  # SIGNOR scores are not confidence


def test_annotator_never_reaches_any_output(result: SignorResult, tmp_path: Path) -> None:
    out = tmp_path / "out"
    write_dataset(
        out,
        {
            "entity": list(result.entities),
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
        },
        result.quarantine,
        result.coverage,
    )
    for path in out.iterdir():
        text = path.read_text("utf-8")
        assert "curator_marker_xyz" not in text and "ANNOTATOR" not in text, path.name


def test_entities_and_complexes(result: SignorResult, predicates: PredicateRegistry) -> None:
    entities = {e.entity_id: e for e in result.entities}
    assert entities["signor:SIGNOR-C1"].taxon_id == HUMAN  # from its members
    assert "signor:SIGNOR-C3" not in entities  # unresolved member: species not established
    assert "signor:SIGNOR-C2" not in entities  # human + mouse members: no taxon invented
    assert entities["signor:SIGNOR-PH1"].entity_type is EntityType.PHENOTYPE
    assert entities["signor:SIGNOR-PH1"].taxon_id is None
    assert not [e for e in entities if e.startswith("CHEBI:")]  # ChEBI owns them (S2-03b)
    assert entities["rnacentral:URS0000000001_9606"].taxon_id == HUMAN
    assert not any(e.entity_type is EntityType.PROTEIN for e in result.entities)
    other = {
        (q.record_id, q.reason_codes[0]) for q in result.quarantine if q.record_type != "source_row"
    }
    assert other == {
        ("signor:SIGNOR-C2", "complex_taxon_undetermined"),
        ("signor:SIGNOR-C4", "complex_taxon_undetermined"),
        ("signor:SIGNOR-C3", "complex_taxon_undetermined"),  # member Q0ZZZ9 unresolved
        ("signor:SIGNOR-C5", "conflicting_list_rows"),
        ("signor:SIGNOR-PF2", "family_taxon_undetermined"),
        ("signor:SIGNOR-PF3", "family_taxon_undetermined"),
        ("signor:SIGNOR-PF5", "family_taxon_undetermined"),
        ("signor:SIGNOR-PF6", "conflicting_list_rows"),
    }
    members = {
        (a.subject_id, a.object_id)
        for a in result.assertions
        if _label(predicates, a.predicate_id) == "has component"
    }
    assert members == {
        ("signor:SIGNOR-C1", "uniprot:Q9ZZZ1"),
        ("signor:SIGNOR-C1", "uniprot:Q9ZZZ7"),
        ("signor:SIGNOR-C1", "CHEBI:15422"),
        ("signor:SIGNOR-C9", "uniprot:Q9ZZZ7"),
        ("signor:SIGNOR-C9", "signor:SIGNOR-PF1"),  # the complex includes some member
    }
    assert entities["signor:SIGNOR-C9"].taxon_id == HUMAN
    assert result.coverage["assertions"] == 23 and result.coverage["evidence"] == 19
    rejected = {q.record_id: q.messages[0] for q in result.quarantine if q.record_type == "entity"}
    assert "Q0ZZZ9" in rejected["signor:SIGNOR-C3"]


def _validated(result: SignorResult, tmp_path: Path):  # type: ignore[no-untyped-def]
    out = tmp_path / "combined"
    write_dataset(
        out,
        {
            "entity": [*IDENTITY_ENTITIES, *CHEMISTRY_ENTITIES, *result.entities],
            "mapping": list(IDENTITY_MAPPINGS),
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
        },
        [],
        {},
    )
    dataset, quarantine = load_dataset(out)
    return validate_dataset(dataset, PrefixRegistry.load(), prior_quarantine=quarantine)


def test_combined_with_identity_passes_validation(result: SignorResult, tmp_path: Path) -> None:
    report = _validated(result, tmp_path)
    codes = {c for q in report.quarantined for c in q.reason_codes}
    assert codes == {"secondary_id_shared"}  # only the synthetic ambiguous identity mappings
    assert len(report.accepted.of("assertion")) == 23


def test_strict_human_projection_negative_controls(
    result: SignorResult, predicates: PredicateRegistry, tmp_path: Path
) -> None:
    report = _validated(result, tmp_path)
    rows = _by_record(result)
    strict = project_causal(
        report.accepted, predicates, ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN))
    )
    included = {e.assertion_id for e in strict.edges}
    reasons = {x.assertion_id: set(x.reasons) for x in strict.exclusions}
    assert rows["SIGNOR-X1"].assertion_id in included
    assert rows["SIGNOR-X3"].assertion_id not in included  # mouse experiment
    assert rows["SIGNOR-X4"].assertion_id not in included  # variable unstated
    assert any("affected_variable_unknown" in r for r in reasons[rows["SIGNOR-X4"].assertion_id])
    assert "non_causal_predicate" in reasons[rows["SIGNOR-X7"].assertion_id]  # form complex
    assert rows["SIGNOR-X8"].assertion_id not in included  # unsigned
    direct = project_causal(
        report.accepted,
        predicates,
        ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN), direct_only=True),
    )
    direct_ids = {e.assertion_id for e in direct.edges}
    assert rows["SIGNOR-X1"].assertion_id in direct_ids
    assert rows["SIGNOR-X14"].assertion_id not in direct_ids  # repression: not shown direct
    assert rows["SIGNOR-X15"].assertion_id not in direct_ids  # DIRECT = f
    permissive = project_causal(
        report.accepted,
        predicates,
        ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN, mode=ContextMode.PERMISSIVE)),
    )
    perm = {e.assertion_id for e in permissive.edges}
    assert rows["SIGNOR-X5"].assertion_id in perm  # unknown taxon (-1): permissive only
    assert rows["SIGNOR-X5"].assertion_id not in included
    assert rows["SIGNOR-X3"].assertion_id not in perm  # mouse is incompatible, not unknown


def test_effect_map_resolves_and_rejects_inconsistent_specs(
    predicates: PredicateRegistry, tmp_path: Path
) -> None:
    effects = load_effect_map(EFFECTS, predicates)
    assert len(effects.entries) == 12
    bad = tmp_path / "bad.toml"
    bad.write_text(
        EFFECTS.read_text("utf-8").replace(
            'direct_relation = "directly positively regulates activity of"',
            'direct_relation = "directly negatively regulates activity of"',
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(EffectMapError, match="has sign -1"):
        load_effect_map(bad, predicates)
    missing = tmp_path / "missing.toml"
    missing.write_text(
        EFFECTS.read_text("utf-8").replace('"regulates quantity of"', '"no such relation"'),
        encoding="utf-8",
    )
    with pytest.raises(EffectMapError, match="no such relation"):
        load_effect_map(missing, predicates)


def test_entity_list_parsing() -> None:
    entries, conflicts = read_entity_list((FIXTURES / "complexes_mini.csv").read_text("utf-8"))
    assert sorted(entries) == ["SIGNOR-C1", "SIGNOR-C2", "SIGNOR-C3", "SIGNOR-C4", "SIGNOR-C9"]
    assert conflicts == ["SIGNOR-C5"]
    with pytest.raises(ValueError, match="header"):
        read_entity_list("a;b\n")


def test_coverage_is_json_serializable(result: SignorResult) -> None:
    json.dumps(result.coverage)
    assert result.coverage["accepted_by_direct"] == {"<empty>": 1, "f": 4, "t": 10}


def test_quoted_text_follows_the_release_dialect(result: SignorResult) -> None:
    by_id = {e.source.record_id: e for e in result.evidence}
    # outer quotes removed, doubled inner quotes undoubled: the dialect of the release
    assert by_id["SIGNOR-X24"].supporting_text == '"Quoted" claim with an inner "quote".'
    annotations = {(a.name, a.value) for a in by_id["SIGNOR-X19"].source_annotations}
    assert ("IDA", "Q9ZZZ2") in annotations  # identifier as stated, before resolution


def test_release_header_must_match(predicates: PredicateRegistry) -> None:
    from lcbkg.sources.signor import _rows

    text = (FIXTURES / "release_mini.tsv").read_text("utf-8").replace("ANNOTATOR", "CURATOR", 1)
    with pytest.raises(ValueError, match="header"):
        _rows(text)


# --- evidence trace through `lcbkg query paths` (S2-02d) ---------------------------------


def _query(directory: Path, capsys: pytest.CaptureFixture[str], *args: str) -> dict:  # type: ignore[type-arg]
    from lcbkg import cli

    base = ["query", "paths", "--input", str(directory), "--predicates", str(PREDICATES)]
    assert cli.main([*base, *args]) == 0
    return json.loads(capsys.readouterr().out)  # type: ignore[no-any-return]


@pytest.fixture
def combined_dir(result: SignorResult, tmp_path: Path) -> Path:
    out = tmp_path / "combined"
    write_dataset(
        out,
        {
            "entity": [*IDENTITY_ENTITIES, *CHEMISTRY_ENTITIES, *result.entities],
            "mapping": [m for m in IDENTITY_MAPPINGS if m.object_id != "uniprot:Q9ZZZ3"],
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
        },
        [],
        {},
    )
    return out


def test_query_paths_evidence_trace(combined_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    payload = _query(
        combined_dir, capsys,
        "--source", "uniprot:Q9ZZZ1", "--target", "uniprot:Q9ZZZ7", "--taxon", HUMAN,
        "--max-length", "1", "--evidence",
    )  # fmt: skip
    edges = [e for p in payload["paths"] for e in p["edges"]]
    direct = next(
        e
        for e in edges
        if "SIGNOR-X1" in {ev["source"]["record_id"] for ev in e["trace"]["evidence"]}
    )
    trace = direct["trace"]
    records = {ev["source"]["record_id"] for ev in trace["evidence"]}
    assert {"SIGNOR-X1", "SIGNOR-X2"} <= records  # both rows behind the merged assertion
    x1 = next(ev for ev in trace["evidence"] if ev["source"]["record_id"] == "SIGNOR-X1")
    assert x1["publication_ids"] == ["pubmed:1001"]
    assert x1["supporting_text"] == "SYNA phosphorylates SYNB."
    assert x1["annotations"]["MECHANISM"] == ["phosphorylation"]
    assert x1["source"]["pointer"] == "release_mini.tsv:2"
    assert trace["entity_taxa"] == {"uniprot:Q9ZZZ1": HUMAN, "uniprot:Q9ZZZ7": HUMAN}
    assert direct["query_flags"] == []
    assert trace["evidence_missing"] == []


def test_query_flags_experimental_taxon_differing_from_entities(
    combined_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # No taxon constraint: entity lookup restricts ids to the query taxon, so a mouse
    # query cannot start from the human accessions SIGNOR states (documented limitation).
    payload = _query(
        combined_dir, capsys,
        "--source", "uniprot:Q9ZZZ1", "--target", "uniprot:Q9ZZZ7", "--max-length", "1",
    )  # fmt: skip
    edges = [e for p in payload["paths"] for e in p["edges"]]
    flagged = {e["context"].get("taxon_id"): e["query_flags"] for e in edges}
    assert flagged[MOUSE] == ["experimental_taxon_differs_from_entity_taxon"]  # SIGNOR-X3
    assert flagged[HUMAN] == []


def test_strict_empty_answer_is_explained(
    combined_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    strict = _query(
        combined_dir, capsys,
        "--source", "signor:SIGNOR-C1", "--target", "signor:SIGNOR-PH1", "--taxon", HUMAN,
    )  # fmt: skip
    assert strict["paths"] == []
    assert strict["excluded_into_target"] == {
        "assertions": 1,
        "by_reason": {"affected_variable_unknown": 1},
        "by_reason_set": {"affected_variable_unknown": 1},
        "included_into_target": 0,
    }
    permissive = _query(
        combined_dir, capsys,
        "--source", "signor:SIGNOR-C1", "--target", "signor:SIGNOR-PH1", "--taxon", HUMAN,
        "--permissive",
    )  # fmt: skip
    (path,) = permissive["paths"]
    assert path["composed_sign"] == -1  # a one-edge path keeps its stated sign
    assert "affected_variable_unknown" in path["edges"][0]["flags"]
    assert path["labels"] == ["SYNC1", "Autophagy_synthetic"]


@pytest.mark.scientific
def test_families_entities_and_membership(
    result: SignorResult, predicates: PredicateRegistry
) -> None:
    families = {
        e.entity_id: e for e in result.entities if e.entity_type is EntityType.PROTEIN_FAMILY
    }
    assert set(families) == {"signor:SIGNOR-PF1", "signor:SIGNOR-PF4"}
    assert families["signor:SIGNOR-PF1"].taxon_id == HUMAN
    assert families["signor:SIGNOR-PF1"].label == "SYNFAM1"
    assert families["signor:SIGNOR-PF1"].sources[0].source_name == "SIGNOR-families"
    members = {
        (a.subject_id, a.object_id)
        for a in result.assertions
        if _label(predicates, a.predicate_id) == "has member"
    }
    assert members == {
        ("signor:SIGNOR-PF1", "uniprot:Q9ZZZ1"),
        ("signor:SIGNOR-PF1", "uniprot:Q9ZZZ7"),
        ("signor:SIGNOR-PF4", "uniprot:Q9ZZZ1"),
        ("signor:SIGNOR-PF4", "uniprot.isoform:Q9ZZZ1-2"),
    }
    assert result.coverage["families"] == {
        "accepted": 2,
        "rejected": {"family_taxon_undetermined": 3},
        "member_problems": {},
    }
    assert result.coverage["family_membership_assertions"] == 4


@pytest.mark.scientific
def test_family_row_is_a_claim_about_the_family(
    result: SignorResult, predicates: PredicateRegistry
) -> None:
    assertion = _by_record(result)["SIGNOR-X10"]
    assert assertion.subject_id == "signor:SIGNOR-PF1"  # never expanded to members
    assert _label(predicates, assertion.predicate_id) == "causally influences"
    x10 = {e.evidence_id for e in result.evidence if e.source.record_id == "SIGNOR-X10"}
    holders = [a for a in result.assertions if x10 & set(a.evidence_ids)]
    assert holders == [assertion]  # no member-level copy of the family claim


@pytest.mark.scientific
def test_family_membership_never_enters_the_projection(
    result: SignorResult, predicates: PredicateRegistry, tmp_path: Path
) -> None:
    report = _validated(result, tmp_path)
    has_member = next(d.predicate_id for d in predicates if d.label == "has member")
    policy = ProjectionPolicy(context=ContextQuery(mode=ContextMode.PERMISSIVE))
    projection = project_causal(report.accepted, predicates, policy)
    assert any(a.predicate_id == has_member for a in report.accepted.of("assertion"))
    assert all(e.predicate_id != has_member for e in projection.edges)
    assert projection.node_types["signor:SIGNOR-PF1"] is EntityType.PROTEIN_FAMILY


def test_query_paths_reports_family_caveat_and_flags(
    combined_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from lcbkg.query.paths import FAMILY_NODE_CAVEAT

    payload = _query(
        combined_dir, capsys,
        "--source", "signor:SIGNOR-PF1", "--target", "uniprot:Q9ZZZ7", "--taxon", HUMAN,
        "--max-length", "1", "--permissive",
    )  # fmt: skip
    (path,) = payload["paths"]
    assert FAMILY_NODE_CAVEAT in path["caveats"]
    assert path["flags"] == []
    assert payload["search"]["pruned_family_intermediate"] == 0
    # ADR 0010 decision 6: each node's entity type is shown (review finding I1)
    assert path["node_types"] == ["protein_family", "protein"]


# --- ChEBI resolution (S2-03b) -----------------------------------------------------------


def _chemistry(*entities: Entity, mappings: list[MappingRecord] | None = None) -> Identity:
    return Identity.from_records(list(entities), mappings or [], entity_types=CHEM)


def test_signor_creates_no_chebi_entities(result: SignorResult) -> None:
    assert not [e for e in result.entities if e.entity_id.startswith("CHEBI:")]
    rows = _by_record(result)
    assert rows["SIGNOR-X5"].subject_id == "CHEBI:15377"  # reference kept
    assert result.coverage["chemistry"]["primary"] >= 3


def test_pubchem_and_rna_entities_still_created(result: SignorResult) -> None:
    ids = {e.entity_id for e in result.entities}
    assert "pubchem.compound:2244" in ids
    assert "rnacentral:URS0000000001_9606" in ids


def test_signor_chebi_secondary_rewritten(predicates: PredicateRegistry) -> None:
    primary = _chem("CHEBI:900377")
    chemistry = _chemistry(
        primary,
        _chem("CHEBI:15379"),
        _chem("CHEBI:15422"),
        mappings=[_secondary("CHEBI:900377", "CHEBI:15377")],
    )
    out = _normalize(predicates, chemistry)
    assert _by_record(out)["SIGNOR-X5"].subject_id == "CHEBI:900377"
    assert out.coverage["chemistry"]["secondary"] == 1
    assert out.coverage["chemistry"]["secondary_ids"] == {"CHEBI:15377": "CHEBI:900377"}


def test_complex_member_chebi_rewrite_is_traced(predicates: PredicateRegistry) -> None:
    chemistry = _chemistry(
        _chem("CHEBI:15377"),
        _chem("CHEBI:15379"),
        _chem("CHEBI:900422"),
        mappings=[_secondary("CHEBI:900422", "CHEBI:15422")],
    )
    out = _normalize(predicates, chemistry)
    members = {(a.subject_id, a.object_id) for a in out.assertions}
    assert ("signor:SIGNOR-C1", "CHEBI:900422") in members
    assert out.coverage["chemistry"]["secondary_ids"] == {"CHEBI:15422": "CHEBI:900422"}


def test_signor_unresolved_chebi_claim_quarantined(predicates: PredicateRegistry) -> None:
    out = _normalize(predicates, _chemistry(_chem("CHEBI:15377"), _chem("CHEBI:15422")))
    assert "SIGNOR-X6" not in _by_record(out)  # oxygen, CHEBI:15379, not in the dataset
    (row,) = [q for q in out.quarantine if q.raw and q.raw.get("SIGNOR_ID") == "SIGNOR-X6"]
    assert "unresolved_identifier" in row.reason_codes
    assert "SIGNOR-X5" in _by_record(out)  # other claims unaffected


def test_complex_with_unresolved_chebi_member_quarantined(predicates: PredicateRegistry) -> None:
    out = _normalize(predicates, _chemistry(_chem("CHEBI:15377"), _chem("CHEBI:15379")))
    assert "signor:SIGNOR-C1" not in {e.entity_id for e in out.entities}
    complexes = {q.record_id for q in out.quarantine if q.record_type == "entity"}
    assert "signor:SIGNOR-C1" in complexes
    assert not [a for a in out.assertions if "signor:SIGNOR-C1" in (a.subject_id, a.object_id)]


def test_cli_signor_requires_chemistry(tmp_path: Path) -> None:
    import argparse

    from lcbkg.sources.commands import _normalize_signor
    from lcbkg.sources.snapshot import SnapshotError

    args = argparse.Namespace(identity=[tmp_path], chemistry=[], config=tmp_path / "s.toml")
    with pytest.raises(SnapshotError, match="--chemistry"):
        _normalize_signor(None, args)  # type: ignore[arg-type]
