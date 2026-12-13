"""ChEBI connected-subset adapter on the release-258 fixture (S2-03b)."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path

import pytest

from lcbkg.contracts import SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo
from lcbkg.contracts.vocab import OntologyAxiomType, Redistribution
from lcbkg.sources.chebi import ChebiResult, normalize_chebi
from lcbkg.sources.output import write_dataset
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "chebi" / "chebi_mini.obo"
TEXT = FIXTURE.read_text(encoding="utf-8")
ATP, ATP3, ATP4, WATER = "CHEBI:15422", "CHEBI:57299", "CHEBI:30616", "CHEBI:15377"


def _config(release: str = "258") -> tuple[SourceConfig, SourceManifest]:
    data = FIXTURE.read_bytes()
    config = SourceConfig(
        resource="ChEBI",
        release=release,
        url=FIXTURE.as_uri(),
        file_name="chebi_mini.obo",
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        license_id="CC-BY-4.0",
    )
    manifest = SourceManifest(
        schema_version=SCHEMA_VERSION,
        resource="ChEBI",
        release=release,
        snapshot_id=f"chebi-{release}-{config.sha256[:12]}",
        retrieval_timestamp=dt.datetime(2099, 1, 2, tzinfo=dt.UTC),
        urls=(config.url,),
        files=(FileChecksum(path="chebi_mini.obo", sha256=config.sha256, size_bytes=len(data)),),
        license=LicenseInfo(license_id="CC-BY-4.0", redistribution=Redistribution.PERMITTED),
        adapter_version="chebi/test",
    )
    return config, manifest


def _run(seeds: set[str], text: str = TEXT, release: str = "258") -> ChebiResult:
    config, manifest = _config(release)
    return normalize_chebi(
        text.splitlines(keepends=True), config, manifest, seeds, PrefixRegistry.load()
    )


def _ids(result: ChebiResult) -> set[str]:
    return {e.entity_id for e in result.entities}


def _typedef_id(label: str) -> str:
    match = re.search(rf"\[Typedef\]\nid: (\S+)\nname: {re.escape(label)}\n", TEXT)
    assert match, label
    return match.group(1)


@pytest.mark.parametrize("seed", [ATP, ATP4])
def test_closure_follows_conjugate_chain_and_ancestors(seed: str) -> None:
    ids = _ids(_run({seed}))
    assert {ATP, ATP3, ATP4} <= ids  # whole conjugate family, from either end
    assert "CHEBI:24431" in ids  # 'chemical entity', an is_a ancestor
    assert WATER not in ids  # not connected to ATP


def test_relations_stay_inside_the_subset() -> None:
    result = _run({ATP})
    ids = _ids(result)
    assert result.relations
    assert all(r.subject_id in ids and r.object_id in ids for r in result.relations)


def test_conjugate_relation_ids_from_typedefs() -> None:
    result = _run({ATP})
    base_of = _typedef_id("is conjugate base of")
    (rel,) = [r for r in result.relations if r.subject_id == ATP4 and r.object_id == ATP3]
    assert rel.axiom_type is OntologyAxiomType.EXISTENTIAL_RESTRICTION
    assert (rel.relation_id, rel.relation_label) == (base_of, "is conjugate base of")
    is_a = [r for r in result.relations if r.subject_id == ATP4 and r.relation_id is None]
    assert is_a and all(r.axiom_type is OntologyAxiomType.SUBCLASS_OF for r in is_a)


def test_has_role_and_other_relationships_not_imported() -> None:
    result = _run({ATP, "CHEBI:990001"})
    labels = {r.relation_label for r in result.relations}
    assert labels <= {None, "is conjugate base of", "is conjugate acid of"}
    assert result.coverage["relationships_not_imported"]["has role"] >= 1


def test_seed_via_alt_id_resolves_and_is_mapped() -> None:
    result = _run({"CHEBI:10789"})  # an alt_id of ATP in release 258
    assert ATP in _ids(result)
    assert result.coverage["seeds"]["resolved_alt_id"] == 1
    assert ("CHEBI:10789", ATP) in {(m.object_id, m.subject_id) for m in result.mappings}


def test_unresolved_seed_listed() -> None:
    result = _run({ATP, "CHEBI:999999999"})
    assert result.coverage["seeds"]["unresolved"] == ["CHEBI:999999999"]
    assert result.coverage["seeds"]["input"] == 2


def test_only_exact_synonyms() -> None:
    (term,) = [e for e in _run({"CHEBI:990001"}).entities if e.entity_id == "CHEBI:990001"]
    assert term.synonyms == ("synthetic one exact",)
    assert term.label == "synthetic term one" and term.taxon_id is None


def test_shared_or_primary_alt_id_quarantined() -> None:
    result = _run({"CHEBI:990001", "CHEBI:990002", "CHEBI:990003", WATER})
    mapped = {m.object_id for m in result.mappings}
    assert "CHEBI:990009" not in mapped and WATER not in mapped
    codes = sorted(c for q in result.quarantine for c in q.reason_codes)
    assert codes == ["alt_id_is_primary", "alt_id_shared", "alt_id_shared"]


def test_obsolete_term_flagged() -> None:
    (term,) = [e for e in _run({"CHEBI:990004"}).entities if e.entity_id == "CHEBI:990004"]
    assert term.obsolete and term.replaced_by == ("CHEBI:990001",)


def test_wrong_data_version_raises() -> None:
    with pytest.raises(ValueError, match="data-version"):
        _run({ATP}, release="257")


def test_output_independent_of_stanza_and_seed_order() -> None:
    head, *stanzas = re.split(r"\n(?=\[Term\]\n)", TEXT)
    *terms, last = stanzas
    last_term, sep, typedefs = last.partition("\n[Typedef]")
    shuffled = "\n".join([head, *reversed([*terms, last_term])]) + "\n" + sep.lstrip("\n")
    shuffled += typedefs
    first, second = _run({ATP, WATER}), _run({WATER, ATP}, text=shuffled)
    for name in ("entities", "relations", "mappings"):
        a = [canonical_dict(r) for r in getattr(first, name)]
        b = [canonical_dict(r) for r in getattr(second, name)]
        if name == "entities":  # raw pointers carry line numbers, which move with the order
            for d in a + b:
                d["sources"][0].pop("raw_record_pointer")
        else:
            for d in a + b:
                d.get("source", {}).pop("raw_record_pointer", None)
                d.pop("ontology_relation_id", None)
                d.pop("mapping_id", None)
        assert sorted(map(str, a)) == sorted(map(str, b)), name


def test_output_validates(tmp_path: Path) -> None:
    result = _run({ATP, WATER, "CHEBI:15379"})
    out = tmp_path / "chebi"
    records = {
        "entity": list(result.entities),
        "ontology_relation": list(result.relations),
        "mapping": list(result.mappings),
    }
    write_dataset(out, records, [], {})  # type: ignore[arg-type]
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, PrefixRegistry.load(), prior_quarantine=quarantine)
    assert report.quarantined == []


def test_no_relation_to_a_quarantined_subset_term() -> None:
    """A parent whose stanza is malformed is quarantined; children must not point at it."""
    broken = TEXT.replace(
        "id: CHEBI:24431\nname: chemical entity\n",
        "id: CHEBI:24431\nname: chemical entity\nthis line has no tag separator\n",
    )
    assert broken != TEXT
    result = _run({ATP}, text=broken)
    assert "CHEBI:24431" not in _ids(result)
    assert [q.record_id for q in result.quarantine] == ["CHEBI:24431"]
    assert not [r for r in result.relations if r.object_id == "CHEBI:24431"]
    assert result.coverage["relations_to_quarantined_terms"] >= 1
