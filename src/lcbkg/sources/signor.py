"""SIGNOR adapter: pinned relation release + entity lists -> assertions (S2-02c, ADR 0009).

Per release row, one :class:`Evidence` (SIGNOR id, release, line, publications, experimental
taxon, the curator sentence and verbatim source annotations) and a contribution to one
:class:`Assertion` (rows with identical subject, predicate, object, context and qualifiers
share an assertion and list all their evidence). The predicate and qualifiers come from the
curated ``EFFECT`` x ``DIRECT`` map (:mod:`lcbkg.sources.signor_map`).

* Proteins are never created here: they resolve against the UniProt identity datasets.
  Complexes (taxon from members, :mod:`lcbkg.sources.signor_complexes`), protein families
  (taxon from members, :mod:`lcbkg.sources.signor_families`; a family claim stays a claim
  about the family, never copied to its members, ADR 0010), phenotypes,
  chemicals (ChEBI/PubChem) and RNAs (RNAcentral, taxon from the id suffix) are created
  with their SIGNOR display names as labels.
* ``TAX_ID`` is the experimental organism: it sets ``Context.taxon_id`` (``-1``/empty =
  unknown). It is independent of the entities' taxa; differences are counted.
* ``ANNOTATOR`` (curator user names) is never read into any output. SIGNOR scores are not
  in the release and are not used as confidence.

Rows are quarantined with every applicable reason: family-inferred rows
(``source_inferred_without_premises``), entity types without a faithful representation
(``unsupported_entity_type``: stimuli, fusion proteins, antibodies),
peptide chains, unresolved or ambiguous identifiers, dangling SIGNOR ids, unmapped effects,
invalid taxa and duplicate SIGNOR ids. Accounting: rows = accepted + quarantined; accepted
rows -> evidence 1:1 -> assertions many:1.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from lcbkg.contracts import Assertion, Context, Entity, Evidence, Qualifiers, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.evidence import SourceAnnotation
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import (
    EntityType,
    EpistemicStatus,
    ExtractionMethod,
    OntologicalLevel,
    ReviewStatus,
)
from lcbkg.normalize.ids import with_minted_id
from lcbkg.sources.signor_complexes import (
    COMPLEX_RE,
    FAMILY_RE,
    ComplexResult,
    Member,
    build_complexes,
    protein_curie,
)
from lcbkg.sources.signor_entities import Identity, ListEntry
from lcbkg.sources.signor_families import FamilyResult, build_families
from lcbkg.sources.signor_map import EffectMap, MappingGapError
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "signor-tsv/0.2.0"
UNSUPPORTED_TYPES = frozenset({"stimulus", "fusion protein", "antibody"})
CHEMICAL_TYPES = frozenset({"chemical", "smallmolecule"})
RNA_TYPES = frozenset({"mirna", "ncrna"})
#: The pinned release header (Oct2026); any other header fails loudly.
RELEASE_COLUMNS = (
    "ENTITYA", "TYPEA", "IDA", "DATABASEA", "ENTITYB", "TYPEB", "IDB", "DATABASEB",
    "EFFECT", "MECHANISM", "RESIDUE", "SEQUENCE", "TAX_ID", "CELL_DATA", "TISSUE_DATA",
    "MODULATOR_COMPLEX", "TARGET_COMPLEX", "MODIFICATIONA", "MODASEQ", "MODIFICATIONB",
    "MODBSEQ", "PMID", "DIRECT", "NOTES", "ANNOTATOR", "SENTENCE", "SIGNOR_ID",
)  # fmt: skip
#: Personal data (curator user names): never read into any output, quarantine included.
PERSONAL_FIELDS = frozenset({"ANNOTATOR"})
#: Source fields kept verbatim as evidence annotations, including the identifiers and
#: names exactly as SIGNOR states them (the assertion may use a resolved primary id).
ANNOTATED_FIELDS = (
    "ENTITYA", "TYPEA", "IDA", "DATABASEA", "ENTITYB", "TYPEB", "IDB", "DATABASEB",
    "EFFECT", "DIRECT", "MECHANISM", "RESIDUE", "SEQUENCE", "MODIFICATIONA", "MODASEQ",
    "MODIFICATIONB", "MODBSEQ", "MODULATOR_COMPLEX", "TARGET_COMPLEX", "NOTES",
)  # fmt: skip
INFERRED_RE = re.compile(r"inferred from .*family member", re.IGNORECASE)
BTO_FIELDS = ("CELL_DATA", "TISSUE_DATA")
_PLACEHOLDER = "0" * 32


@dataclass
class SignorResult:
    """Normalized records, adapter quarantine and coverage."""

    entities: list[Entity] = field(default_factory=list)
    assertions: list[Assertion] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SignorSnapshot:
    """One verified snapshot: its config, manifest and text."""

    config: SourceConfig
    manifest: SourceManifest
    text: str


@dataclass(frozen=True)
class _Side:
    curie: str
    entity_type: EntityType
    taxon: str | None


class _Normalizer:
    def __init__(
        self,
        identity: Identity,
        effects: EffectMap,
        predicates: PredicateRegistry,
        registry: PrefixRegistry,
        complexes: ComplexResult,
        phenotypes: dict[str, ListEntry],
        phenotype_conflicts: frozenset[str] = frozenset(),
        families: FamilyResult | None = None,
    ) -> None:
        self.phenotype_conflicts = phenotype_conflicts
        self.families = families or FamilyResult()
        self.identity = identity
        self.effects = effects
        self.predicates = predicates
        self.registry = registry
        self.complexes = complexes
        self.phenotypes = phenotypes
        self.chemistry = Identity()
        self.cited_chebi: set[str] = set()
        self.names: dict[str, Counter[str]] = defaultdict(Counter)
        self.rna_taxa: dict[str, str] = {}
        self.counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.dropped: list[list[str]] = []

    def side(self, row: dict[str, str], s: str) -> tuple[_Side | None, str]:
        kind, value, database = row[f"TYPE{s}"], row[f"ID{s}"].strip(), row[f"DATABASE{s}"]
        if kind in UNSUPPORTED_TYPES:
            return None, "unsupported_entity_type"
        expected: dict[str, tuple[str, ...]] = {
            "protein": ("UNIPROT",),
            "complex": ("SIGNOR",),
            "proteinfamily": ("SIGNOR",),
            "phenotype": ("SIGNOR",),
        }
        expected |= dict.fromkeys(CHEMICAL_TYPES, ("ChEBI", "PUBCHEM"))
        expected |= dict.fromkeys(RNA_TYPES, ("RNAcentral",))
        if kind in expected and database not in expected[kind]:
            return None, "unsupported_identifier_database"
        if kind == "protein":
            if "-PRO_" in value:
                return None, "protein_chain_not_represented"
            resolution = self.identity.resolve(protein_curie(value))
            if resolution.entity is None:
                ambiguous = resolution.how == "ambiguous"
                return (
                    None,
                    "ambiguous_secondary_accession" if ambiguous else "unresolved_identifier",
                )
            if resolution.how == "secondary":
                self.counts["resolved_via_secondary"][value] += 1
            entity = resolution.entity
            return _Side(entity.entity_id, entity.entity_type, entity.taxon_id), ""
        if kind == "complex" and COMPLEX_RE.fullmatch(value):
            taxon = self.complexes.taxa.get(value)
            if taxon is None:
                listed = value in self.complexes.listed
                return None, "signor_entity_quarantined" if listed else "dangling_signor_entity"
            return _Side(f"signor:{value}", EntityType.PROTEIN_COMPLEX, taxon), ""
        if kind == "proteinfamily" and FAMILY_RE.fullmatch(value):
            taxon = self.families.taxa.get(value)
            if taxon is None:
                listed = value in self.families.listed
                return None, "signor_entity_quarantined" if listed else "dangling_signor_entity"
            return _Side(f"signor:{value}", EntityType.PROTEIN_FAMILY, taxon), ""
        if kind == "phenotype":
            if value in self.phenotype_conflicts:
                return None, "signor_entity_quarantined"
            if value not in self.phenotypes:
                return None, "dangling_signor_entity"
            return _Side(f"signor:{value}", EntityType.PHENOTYPE, None), ""
        if kind in CHEMICAL_TYPES:
            curie = self.registry.normalize(value)
            if curie is None:
                return None, "invalid_identifier"
            if curie.startswith("CHEBI:"):  # ChEBI owns chemical entities (S2-03b)
                self.cited_chebi.add(curie)
                found = self.chemistry.resolve(curie)
                if found.entity is None:
                    ambiguous = found.how == "ambiguous"
                    code = "ambiguous_secondary_accession" if ambiguous else "unresolved_identifier"
                    return None, code
                return _Side(found.entity.entity_id, EntityType.CHEMICAL_ENTITY, None), ""
            self.names[curie][row[f"ENTITY{s}"].strip()] += 1
            return _Side(curie, EntityType.CHEMICAL_ENTITY, None), ""
        if kind in RNA_TYPES:
            curie = self.registry.normalize(f"rnacentral:{value}")
            suffix = re.search(r"_(\d+)$", value)
            if curie is None:
                return None, "invalid_identifier"
            if suffix is None:
                return None, "taxon_unknown"
            self.names[curie][row[f"ENTITY{s}"].strip()] += 1
            self.rna_taxa[curie] = f"NCBITaxon:{suffix.group(1)}"
            return _Side(curie, EntityType.RNA, self.rna_taxa[curie]), ""
        return None, "unknown_entity_type"

    def taxon(self, raw: str) -> tuple[str | None, bool]:
        value = raw.strip()
        if value in ("", "-1"):
            return None, True
        curie = f"NCBITaxon:{value}"
        return (
            (curie, True)
            if value.isdigit() and self.registry.check(curie) is None
            else (None, False)
        )

    def publications(self, raw: str, signor_id: str) -> list[str]:
        out: list[str] = []
        for token in (t.strip() for t in re.split(r"[;,|]", raw)):
            if not token or token.lower() == "other":
                self.counts["publication"]["none_stated" if not token else "other"] += 1
                continue
            curie = None
            if token.isdigit():
                curie = f"pubmed:{token}"
            elif token.startswith("NBK"):
                curie = f"ncbibook:{token}"
            elif token.startswith("PMC"):
                curie = f"pmc:{token}"
            if curie is None or self.registry.check(curie) is not None:
                self.counts["publication"]["dropped"] += 1
                self.dropped.append([signor_id, "PMID", token])
            elif curie not in out:
                out.append(curie)
                self.counts["publication"][curie.partition(":")[0]] += 1
        return out

    def annotations(self, row: dict[str, str]) -> list[SourceAnnotation]:
        out: list[SourceAnnotation] = []
        for name in ANNOTATED_FIELDS:
            value = row[name].strip()
            if value:
                out.append(SourceAnnotation(name=name, value=value))
        for name in BTO_FIELDS:
            for token in (t.strip() for t in row[name].split(";")):
                if token:
                    curie = self.registry.normalize(token)
                    if curie is None:
                        self.counts["bto_not_normalized"][name] += 1
                    out.append(SourceAnnotation(name=name, value=curie or token))
        return list(dict.fromkeys(out))


def _row_quarantine(
    row: dict[str, str], line_no: int, codes: list[str], file_name: str
) -> Quarantined:
    unique = sorted(set(codes))
    kept = {k: row[k] for k in RELEASE_COLUMNS if k not in PERSONAL_FIELDS}  # allowlist
    return Quarantined(
        record_type="source_row",
        record_id=None,
        location=f"{file_name}:{line_no}",
        reason_codes=tuple(unique),
        messages=tuple(f"SIGNOR {row.get('SIGNOR_ID', '?')}: {code}" for code in unique),
        raw=kept,
    )


def _evidence(
    snapshot: SignorSnapshot,
    record_id: str,
    line_no: int,
    **fields: Any,
) -> Evidence:
    config, manifest = snapshot.config, snapshot.manifest
    version = config.release if config.release_kind == "official" else manifest.snapshot_id
    record = Evidence(
        schema_version=SCHEMA_VERSION,
        evidence_id=f"lcbkg:e-{_PLACEHOLDER}",
        source=SourceRecordRef(
            source_name=config.resource,
            source_version=version,
            record_id=record_id,
            raw_record_pointer=f"{config.file_name}:{line_no}",
        ),
        retrieval_date=manifest.retrieval_timestamp.date(),
        extraction_method=ExtractionMethod.DATABASE_IMPORT,
        review_status=ReviewStatus.SOURCE_CURATED,
        license_id=config.license_id,
        **fields,
    )
    return with_minted_id(record)


def _assertion(
    subject: str, predicate: str, obj: str, context: Context, qualifiers: Qualifiers, evidence: str
) -> Assertion:
    record = Assertion(
        schema_version=SCHEMA_VERSION,
        assertion_id=f"lcbkg:a-{_PLACEHOLDER}",
        subject_id=subject,
        predicate_id=predicate,
        object_id=obj,
        context=context,
        qualifiers=qualifiers,
        evidence_ids=(evidence,),
    )
    return with_minted_id(record)


class _Collector:
    """Groups assertions by minted id and accumulates their evidence."""

    def __init__(self) -> None:
        self.assertions: dict[str, Assertion] = {}
        self.evidence_ids: dict[str, list[str]] = defaultdict(list)

    def add(self, assertion: Assertion) -> None:
        self.assertions.setdefault(assertion.assertion_id, assertion)
        self.evidence_ids[assertion.assertion_id] += assertion.evidence_ids

    def records(self) -> list[Assertion]:
        out = []
        for aid in sorted(self.assertions):
            data = self.assertions[aid].model_dump()
            data["evidence_ids"] = tuple(sorted(set(self.evidence_ids[aid])))
            out.append(Assertion.model_validate(data))
        return out


def _rows(text: str) -> list[tuple[int, dict[str, str]]]:
    """Rows of the release with their end line numbers.

    Dialect: tab-separated, fields optionally enclosed in double quotes with doubled inner
    quotes (verified on Oct2026: for every field, the parsed value equals the raw value
    with one outer quote pair removed and inner quotes undoubled). The header must equal
    the pinned columns.

    Raises:
        ValueError: on another header or a row whose field count differs.
    """
    reader = csv.DictReader(
        io.StringIO(text, newline=""), delimiter="\t", quotechar='"', doublequote=True, strict=True
    )
    if tuple(reader.fieldnames or ()) != RELEASE_COLUMNS:
        raise ValueError(f"release header differs from the pinned columns: {reader.fieldnames}")
    rows = []
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise ValueError(f"line {reader.line_num}: field count differs from header")
        rows.append((reader.line_num, row))
    return rows


def normalize_signor(
    release: SignorSnapshot,
    complexes_list: SignorSnapshot,
    phenotypes_list: SignorSnapshot,
    families_list: SignorSnapshot,
    identity: Identity,
    chemistry: Identity,
    effects: EffectMap,
    predicates: PredicateRegistry,
    registry: PrefixRegistry,
) -> SignorResult:
    """Normalize verified SIGNOR snapshots against loaded protein and ChEBI identity.

    ChEBI ids on claim sides and complex members resolve against ``chemistry`` (the ChEBI
    dataset, S2-03b): no ``CHEBI:`` entity is created here; an unresolved id quarantines
    the claim or blocks the complex (``unresolved_identifier``).

    Raises:
        ValueError: on a structurally malformed release or entity list (explicit failure,
            not permissive parsing), or a predicate missing from the registry.
    """
    from lcbkg.sources.signor_entities import complex_members, read_entity_list

    complex_entries, complex_conflicts = read_entity_list(complexes_list.text)
    phenotype_entries, phenotype_conflicts = read_entity_list(phenotypes_list.text)
    family_entries, family_conflicts = read_entity_list(families_list.text)
    families = build_families(family_entries, identity)
    families.listed |= set(family_conflicts)
    complexes = build_complexes(complex_entries, identity, registry, families, chemistry)
    complexes.listed |= set(complex_conflicts)
    norm = _Normalizer(
        identity,
        effects,
        predicates,
        registry,
        complexes,
        phenotype_entries,
        frozenset(phenotype_conflicts),
        families,
    )
    norm.chemistry = chemistry
    by_label = {d.label: d.predicate_id for d in predicates}
    has_component = by_label["has component"]
    has_member = by_label["has member"]
    result = SignorResult()
    collector = _Collector()
    rows = _rows(release.text)
    ids = Counter(row["SIGNOR_ID"] for _, row in rows)
    file_name = release.config.file_name
    accepted_rows = 0
    taxon_differs = 0
    used: set[str] = set()
    for line_no, row in rows:
        codes: list[str] = []
        if INFERRED_RE.search(row["NOTES"]):
            codes.append("source_inferred_without_premises")
        if ids[row["SIGNOR_ID"]] > 1:
            codes.append("duplicate_record_id")
        a, code_a = norm.side(row, "A")
        b, code_b = norm.side(row, "B")
        codes += [c for c in (code_a, code_b) if c]
        context_taxon, taxon_ok = norm.taxon(row["TAX_ID"])
        if not taxon_ok:
            codes.append("invalid_taxon")
        mapped = None
        try:
            object_type = b.entity_type if b else EntityType.PROTEIN  # type only picks the variable
            mapped = effects.lookup(row["EFFECT"], row["DIRECT"], object_type)
        except MappingGapError as gap:
            codes.append(gap.code)
        if mapped is not None and a is not None and b is not None:
            definition = predicates.get(mapped.predicate_id)
            if definition is None:
                raise ValueError(f"predicate {mapped.predicate_id} missing from the registry")
            if a.entity_type not in definition.domain_types:
                codes.append("predicate_domain_violation")
            if b.entity_type not in definition.range_types:
                codes.append("predicate_range_violation")
        if codes or a is None or b is None or mapped is None:
            result.quarantine.append(_row_quarantine(row, line_no, codes, file_name))
            continue
        accepted_rows += 1
        context = Context(taxon_id=context_taxon)
        used.update((a.curie, b.curie))
        entity_taxa = {s.taxon for s in (a, b) if s.taxon}
        if context_taxon and entity_taxa - {context_taxon}:
            taxon_differs += 1  # e.g. a mouse experiment stated on human protein entries
        sentence = row["SENTENCE"].strip()
        evidence = _evidence(
            release,
            row["SIGNOR_ID"],
            line_no,
            publication_ids=tuple(norm.publications(row["PMID"], row["SIGNOR_ID"])),
            context=context,
            supporting_text=sentence or None,
            source_annotations=tuple(norm.annotations(row)),
        )
        result.evidence.append(evidence)
        qualifiers = Qualifiers(
            sign=mapped.sign,
            directness=mapped.directness,
            epistemic_status=EpistemicStatus.IMPORTED_CURATED,
            object_variable=mapped.object_variable,
        )
        collector.add(
            _assertion(
                a.curie, mapped.predicate_id, b.curie, context, qualifiers, evidence.evidence_id
            )
        )
        norm.counts["predicate"][predicates.get(mapped.predicate_id).label] += 1  # type: ignore[union-attr]

    used.update(
        m.curie
        for members in complexes.members.values()
        for m in members
        if m.entity_type is EntityType.CHEMICAL_ENTITY
    )
    membership = _membership(
        result, collector, complexes_list, complex_entries, complexes.members, has_component
    )
    family_membership = _membership(
        result, collector, families_list, family_entries, families.members, has_member
    )
    _list_quarantine(
        result,
        complexes_list,
        complex_entries,
        complexes.rejected,
        complexes.member_problems,
        "complex",
    )
    _list_quarantine(
        result,
        families_list,
        family_entries,
        families.rejected,
        families.member_problems,
        "family",
    )
    for list_name, conflicts in (
        ("complexes", complex_conflicts),
        ("phenotypes", phenotype_conflicts),
        ("families", family_conflicts),
    ):
        for signor_id in conflicts:
            result.quarantine.append(
                Quarantined(
                    record_type="entity",
                    record_id=f"signor:{signor_id}",
                    location=list_name,
                    reason_codes=("conflicting_list_rows",),
                    messages=(f"{signor_id} has differing rows in the {list_name} list",),
                )
            )

    result.assertions = collector.records()
    result.entities = _entities(
        norm,
        complexes,
        complex_entries,
        phenotype_entries,
        used,
        release,
        complexes_list,
        phenotypes_list,
    )
    result.entities += _family_entities(families, family_entries, families_list)
    result.coverage = _coverage(
        result, rows, accepted_rows, membership, taxon_differs, norm, complexes, release
    )
    result.coverage["families"] = {
        "accepted": len(families.taxa),
        "rejected": dict(sorted(Counter(c for c, _ in families.rejected.values()).items())),
        "member_problems": dict(sorted(Counter(c for *_, c in families.member_problems).items())),
    }
    result.coverage["family_membership_assertions"] = family_membership
    member_chebi = {
        c
        for entry in complex_entries.values()
        for m in complex_members(entry)
        if (c := registry.normalize(m)) and c.startswith("CHEBI:")
    }
    cited = sorted(norm.cited_chebi | member_chebi)
    outcomes = Counter(chemistry.resolve(c).how for c in cited)
    result.coverage["chemistry"] = {
        "note": "distinct ChEBI ids cited by claims or complex members, by resolution",
        **{k: outcomes[k] for k in ("primary", "secondary", "obsolete", "ambiguous", "unresolved")},
        "unresolved_ids": [c for c in cited if chemistry.resolve(c).entity is None],
        # cited secondary id -> primary used (claims and complex members): the rewrite trace
        "secondary_ids": {
            c: found.entity.entity_id
            for c in cited
            if (found := chemistry.resolve(c)).how == "secondary" and found.entity is not None
        },
    }
    result.coverage["chemistry_datasets"] = list(chemistry.sources)
    return result


def _membership(
    result: SignorResult,
    collector: _Collector,
    snapshot: SignorSnapshot,
    entries: dict[str, ListEntry],
    members: dict[str, list[Member]],
    predicate_id: str,
) -> int:
    """Membership assertions of accepted groups: one evidence record per list row."""
    count = 0
    for group_id, group in sorted(members.items()):
        evidence = _evidence(snapshot, group_id, entries[group_id].line_no)
        result.evidence.append(evidence)
        for member in group:
            qualifiers = Qualifiers(epistemic_status=EpistemicStatus.IMPORTED_CURATED)
            collector.add(
                _assertion(
                    f"signor:{group_id}",
                    predicate_id,
                    member.curie,
                    Context(),
                    qualifiers,
                    evidence.evidence_id,
                )
            )
            count += 1
    return count


def _list_quarantine(
    result: SignorResult,
    snapshot: SignorSnapshot,
    entries: dict[str, ListEntry],
    rejected: dict[str, tuple[str, str]],
    member_problems: list[tuple[str, str, str]],
    kind: str,
) -> None:
    """Quarantine records for rejected groups and member problems of a SIGNOR list."""
    file_name = snapshot.config.file_name
    for group_id, (code, detail) in sorted(rejected.items()):
        entry = entries[group_id]
        result.quarantine.append(
            Quarantined(
                record_type="entity",
                record_id=f"signor:{group_id}",
                location=f"{file_name}:{entry.line_no}",
                reason_codes=(code,),
                messages=(detail,),
                raw={"signor_id": group_id, "name": entry.name, "members": entry.detail},
            )
        )
    for group_id, value, code in member_problems:
        result.quarantine.append(
            Quarantined(
                record_type="membership",
                record_id=f"signor:{group_id}",
                location=f"{file_name}:{entries[group_id].line_no}",
                reason_codes=(code,),
                messages=(f"member {value}",),
                raw={kind: group_id, "member": value},
            )
        )


def _family_entities(
    families: FamilyResult, entries: dict[str, ListEntry], snapshot: SignorSnapshot
) -> list[Entity]:
    """``protein_family`` entities of accepted families, labelled with the family name."""
    return [
        _entity(
            f"signor:{family_id}",
            EntityType.PROTEIN_FAMILY,
            entries[family_id].name,
            _source(snapshot, family_id, entries[family_id].line_no),
            taxon_id=taxon,
        )
        for family_id, taxon in sorted(families.taxa.items())
    ]


def _source(snapshot: SignorSnapshot, record_id: str, line_no: int | None) -> SourceRecordRef:
    config, manifest = snapshot.config, snapshot.manifest
    version = config.release if config.release_kind == "official" else manifest.snapshot_id
    pointer = f"{config.file_name}:{line_no}" if line_no else None
    return SourceRecordRef(
        source_name=config.resource,
        source_version=version,
        record_id=record_id,
        raw_record_pointer=pointer,
    )


def _entity(
    curie: str, kind: EntityType, label: str | None, source: SourceRecordRef, **kw: Any
) -> Entity:
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=kind,
        ontological_level=OntologicalLevel.CLASS,
        label=label,
        sources=(source,),
        **kw,
    )


def _entities(
    norm: _Normalizer,
    complexes: ComplexResult,
    complex_entries: dict[str, ListEntry],
    phenotype_entries: dict[str, ListEntry],
    used: set[str],
    release: SignorSnapshot,
    complexes_list: SignorSnapshot,
    phenotypes_list: SignorSnapshot,
) -> list[Entity]:
    out: list[Entity] = []
    for signor_id, taxon in sorted(complexes.taxa.items()):
        entry = complex_entries[signor_id]
        source = _source(complexes_list, signor_id, entry.line_no)
        out.append(
            _entity(
                f"signor:{signor_id}",
                EntityType.PROTEIN_COMPLEX,
                entry.name,
                source,
                taxon_id=taxon,
            )
        )
    for signor_id, entry in sorted(phenotype_entries.items()):
        source = _source(phenotypes_list, signor_id, entry.line_no)
        out.append(_entity(f"signor:{signor_id}", EntityType.PHENOTYPE, entry.name, source))
    for curie in sorted(c for c in used if c.split(":")[0] in ("pubchem.compound", "rnacentral")):
        names = sorted(norm.names[curie].items(), key=lambda kv: (-kv[1], kv[0]))
        label = names[0][0] if names else None
        synonyms = tuple(n for n, _ in names[1:] if n and n != label)
        # unnamed: only stated as a complex member, so the complexes list is the source
        source = _source(release if names else complexes_list, curie, None)
        if curie.startswith("rnacentral:"):
            out.append(
                _entity(
                    curie,
                    EntityType.RNA,
                    label,
                    source,
                    synonyms=synonyms,
                    taxon_id=norm.rna_taxa[curie],
                )
            )
        else:
            out.append(_entity(curie, EntityType.CHEMICAL_ENTITY, label, source, synonyms=synonyms))
    return out


def _coverage(
    result: SignorResult,
    rows: list[tuple[int, dict[str, str]]],
    accepted_rows: int,
    membership: int,
    taxon_differs: int,
    norm: _Normalizer,
    complexes: ComplexResult,
    release: SignorSnapshot,
) -> dict[str, Any]:
    row_quarantine = [q for q in result.quarantine if q.record_type == "source_row"]
    reasons = Counter(code for q in row_quarantine for code in q.reason_codes)
    accepted_ids = {e.source.record_id for e in result.evidence if e.source.source_name == "SIGNOR"}
    accepted = [row for _, row in rows if row["SIGNOR_ID"] in accepted_ids]
    manifest = release.manifest
    return {
        "note": "Adapter-level counts; `lcbkg build` validation may quarantine further records. "
        "Row reasons are counted per row (a row may have several).",
        "source": {
            "resource": manifest.resource,
            "release": manifest.release,
            "snapshot_id": manifest.snapshot_id,
            "adapter_version": ADAPTER_VERSION,
        },
        "rows": {
            "input": len(rows),
            "accepted": accepted_rows,
            "quarantined": len(row_quarantine),
        },
        "row_quarantine_reasons": dict(sorted(reasons.items())),
        "accepted_by_effect": dict(sorted(Counter(r["EFFECT"] for r in accepted).items())),
        "accepted_by_direct": dict(
            sorted(Counter(r["DIRECT"] or "<empty>" for r in accepted).items())
        ),
        "accepted_by_experimental_taxon": dict(
            Counter(r["TAX_ID"].strip() or "<empty>" for r in accepted).most_common(10)
        ),
        "rows_experimental_taxon_differs_from_entity_taxon": taxon_differs,
        "identity_datasets": list(norm.identity.sources),
        "assertions": len(result.assertions),
        "membership_assertions": membership,
        "evidence": len(result.evidence),
        "entities_by_type": dict(
            sorted(Counter(e.entity_type.value for e in result.entities).items())
        ),
        "complexes": {
            "accepted": len(complexes.taxa),
            "rejected": dict(sorted(Counter(c for c, _ in complexes.rejected.values()).items())),
            "member_problems": dict(
                sorted(Counter(c for *_, c in complexes.member_problems).items())
            ),
        },
        "other_quarantine": dict(
            sorted(
                Counter(
                    f"{q.record_type}:{code}"
                    for q in result.quarantine
                    if q.record_type != "source_row"
                    for code in q.reason_codes
                ).items()
            )
        ),
        "rows_by_predicate": dict(sorted(norm.counts["predicate"].items())),
        "publications": dict(sorted(norm.counts["publication"].items())),
        "resolved_via_secondary": dict(sorted(norm.counts["resolved_via_secondary"].items())),
        "bto_not_normalized": dict(sorted(norm.counts["bto_not_normalized"].items())),
        "dropped_values": sorted(norm.dropped),
    }
