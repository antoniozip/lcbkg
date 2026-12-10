"""UniProtKB/Swiss-Prot adapter: pinned division ``.dat.gz`` -> protein identity (S2-02b).

Per reviewed entry (ADR 0009):

* one ``protein`` :class:`Entity` ``uniprot:<primary accession>``; ``taxon_id`` from the
  entry's own ``OX`` line (the only source of protein taxon in LCB-KG); label = the
  recommended full name; synonyms = the entry's own short and alternative names
  (names of chains/domains under ``Contains:``/``Includes:`` are excluded); xrefs =
  the gene records UniProt cross-references (HGNC, MGI, RGD, NCBI Gene). Gene names
  (``GN``) are not imported as protein synonyms: gene and protein stay distinct, and a
  shared symbol never links them;
* one ``protein_isoform`` :class:`Entity` ``uniprot.isoform:<id>`` per isoform listed
  under ``ALTERNATIVE PRODUCTS`` whose id belongs to this entry's primary accession
  (ids of other entries' accessions are counted, not created), linked to the entry by a
  ``broad`` source-xref :class:`MappingRecord` (the entry covers all its isoforms); the
  isoform label is constructed by the adapter as ``<recommended name> isoform <name>``;
* one ``exact`` ``source_secondary_id`` :class:`MappingRecord` per secondary accession.

Whole-entry quarantine: syntax errors, non-reviewed entries, invalid primary accession,
not exactly one taxon, missing or multiple recommended names, and duplicate primary
accessions. Value-level drops are counted: invalid secondary accessions, isoform ids
that are invalid, gene xrefs that fail the prefix registry, unparsed isoform blocks.
Every secondary-accession claim is emitted. A secondary that several entries claim
(demerged entries, possibly in different division files) or that is a primary accession
is ambiguous; build validation quarantines all its claims dataset-wide
(``secondary_id_shared`` / ``secondary_id_is_primary``). Peptide chains
(``PRO_`` ids) are not represented in this step.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from lcbkg.contracts import Entity, MappingRecord, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.vocab import EntityType, MappingMethod, MappingRelation, OntologicalLevel
from lcbkg.normalize.ids import with_minted_id
from lcbkg.sources import uniprot_flat as flat
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "uniprot-flat/0.1.0"
#: ``DR`` databases imported as gene cross-references -> CURIE prefix as written by UniProt
#: (normalized through the prefix registry). Values that already carry a prefix keep it.
GENE_XREF_DATABASES = {"HGNC": "", "MGI": "", "RGD": "RGD", "GeneID": "NCBIGene"}
#: ``Sequence=`` values that are statuses; anything else lists variant-sequence (VSP) ids.
SEQUENCE_STATES = frozenset({"Displayed", "External", "Not described"})
_PLACEHOLDER = "0" * 32


class EntryError(ValueError):
    """A whole-entry normalization problem with a stable reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class UniProtResult:
    """Normalized records, adapter quarantine and coverage counts."""

    entities: list[Entity] = field(default_factory=list)
    mappings: list[MappingRecord] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


@dataclass
class _EntryOutput:
    protein: Entity
    isoforms: list[Entity]
    isoform_links: list[MappingRecord]
    secondary: list[str]


class _Builder:
    def __init__(self, config: SourceConfig, registry: PrefixRegistry) -> None:
        self.config = config
        self.registry = registry
        self.counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.dropped: list[list[str]] = []

    def source(self, accession: str, line_no: int) -> SourceRecordRef:
        return SourceRecordRef(
            source_name=self.config.resource,
            source_version=self.config.release,
            record_id=accession,
            raw_record_pointer=f"{self.config.file_name}:{line_no}",
        )

    def _curie(self, prefix: str, local_id: str) -> str | None:
        curie = f"{prefix}:{local_id}"
        return curie if self.registry.check(curie) is None else None

    def _gene_xrefs(self, entry: flat.FlatEntry, accession: str) -> list[str]:
        xrefs: list[str] = []
        for database, value in flat.db_refs(entry, GENE_XREF_DATABASES):
            prefix = GENE_XREF_DATABASES[database]
            raw = f"{prefix}:{value}" if prefix else value
            curie = self.registry.normalize(raw)
            if curie is None:
                self.counts["gene_xref_invalid"][database] += 1
                self.dropped.append([accession, f"DR {database}", value])
            elif curie not in xrefs:
                xrefs.append(curie)
                self.counts["gene_xref_kept"][curie.partition(":")[0]] += 1
        return xrefs

    def _isoforms(
        self, entry: flat.FlatEntry, protein: Entity, accession: str, secondary: set[str]
    ) -> tuple[list[Entity], list[MappingRecord]]:
        found, errors = flat.isoforms(entry)
        for error in errors:
            self.counts["isoform_block_unparsed"]["entries"] += 1
            self.dropped.append([accession, "CC ALTERNATIVE PRODUCTS", error])
        entities: dict[str, Entity] = {}
        links = []
        for isoform in found:
            status = isoform.sequence if isoform.sequence in SEQUENCE_STATES else "described"
            self.counts["isoform_sequence"][status] += 1
            own: list[str] = []
            for iso_id in isoform.iso_ids:
                base = iso_id.rpartition("-")[0]
                if base != accession:
                    kind = (
                        "entry_secondary_accession"
                        if base in secondary
                        else "other_entry_accession"
                    )
                    self.counts["isoform_ids"][kind] += 1
                    continue
                curie = self._curie("uniprot.isoform", iso_id)
                if curie is None:
                    self.counts["isoform_ids"]["invalid"] += 1
                    self.dropped.append([accession, "IsoId", iso_id])
                elif curie in entities or curie in own:
                    self.counts["isoform_ids"]["duplicate"] += 1
                else:
                    own.append(curie)
            if not own:
                continue
            # One isoform listed under several own ids: one entity, the others as aliases.
            entities[own[0]] = Entity(
                schema_version=SCHEMA_VERSION,
                entity_id=own[0],
                entity_type=EntityType.PROTEIN_ISOFORM,
                ontological_level=OntologicalLevel.CLASS,
                taxon_id=protein.taxon_id,
                label=f"{protein.label} isoform {isoform.name}",
                synonyms=tuple(dict.fromkeys(isoform.synonyms)),
                sources=protein.sources,
            )
            links.append(self._isoform_link(own[0], protein))
            self.counts["isoform_ids"]["created"] += 1
            for alias in own[1:]:
                links.append(self._isoform_alias(own[0], alias, protein))
                self.counts["isoform_ids"]["alias"] += 1
        return list(entities.values()), links

    def _isoform_alias(self, isoform_id: str, alias: str, protein: Entity) -> MappingRecord:
        record = MappingRecord(
            schema_version=SCHEMA_VERSION,
            mapping_id=f"lcbkg:m-{_PLACEHOLDER}",
            subject_id=isoform_id,
            relation=MappingRelation.EXACT,
            object_id=alias,
            method=MappingMethod.SOURCE_XREF,
            mapping_version=f"{self.config.resource}-{self.config.release}",
            source=protein.sources[0],
            justification="UniProt ALTERNATIVE PRODUCTS lists this isoform under several "
            "isoform ids of the same entry.",
        )
        return with_minted_id(record)

    def _isoform_link(self, isoform_id: str, protein: Entity) -> MappingRecord:
        record = MappingRecord(
            schema_version=SCHEMA_VERSION,
            mapping_id=f"lcbkg:m-{_PLACEHOLDER}",
            subject_id=isoform_id,
            relation=MappingRelation.BROAD,
            object_id=protein.entity_id,
            method=MappingMethod.SOURCE_XREF,
            mapping_version=f"{self.config.resource}-{self.config.release}",
            source=protein.sources[0],
            justification="UniProt ALTERNATIVE PRODUCTS: isoform listed by the entry; the "
            "entry (broader) covers all its isoforms. Not an identity mapping.",
        )
        return with_minted_id(record)

    def secondary_mapping(self, protein: Entity, secondary: str) -> MappingRecord:
        record = MappingRecord(
            schema_version=SCHEMA_VERSION,
            mapping_id=f"lcbkg:m-{_PLACEHOLDER}",
            subject_id=protein.entity_id,
            relation=MappingRelation.EXACT,
            object_id=secondary,
            method=MappingMethod.SOURCE_SECONDARY_ID,
            mapping_version=f"{self.config.resource}-{self.config.release}",
            source=protein.sources[0],
            justification="AC line: secondary accession of the same UniProt entry",
        )
        return with_minted_id(record)

    def build(self, entry: flat.FlatEntry) -> _EntryOutput:
        if entry.errors:
            raise EntryError("flatfile_syntax_error", "; ".join(entry.errors))
        if flat.id_status(entry) != "Reviewed":
            raise EntryError("not_reviewed_entry", f"ID status {flat.id_status(entry)!r}")
        acs = flat.accessions(entry)
        primary = self._curie("uniprot", acs[0]) if acs else None
        if primary is None:
            raise EntryError("invalid_accession", f"primary accession {acs[:1]}")
        accession = acs[0]
        taxa = flat.taxon_ids(entry)
        if len(set(taxa)) != 1:
            raise EntryError("taxon_not_unique", f"OX taxa {taxa}")
        names = flat.names(entry)
        if names.errors:
            raise EntryError("flatfile_syntax_error", "; ".join(names.errors))
        if len(names.recommended) != 1:
            raise EntryError("recommended_name_not_unique", f"RecName Full {names.recommended}")
        for flag in names.flags:
            self.counts["flags"][flag] += 1
        self.counts["names_not_imported"].update(names.not_imported)
        label = names.recommended[0]
        synonyms = [n for n in dict.fromkeys(names.short + names.alternative) if n != label]
        protein = Entity(
            schema_version=SCHEMA_VERSION,
            entity_id=primary,
            entity_type=EntityType.PROTEIN,
            ontological_level=OntologicalLevel.CLASS,
            taxon_id=f"NCBITaxon:{taxa[0]}",
            label=label,
            synonyms=tuple(synonyms),
            xrefs=tuple(self._gene_xrefs(entry, accession)),
            sources=(self.source(accession, entry.line_no),),
        )
        secondary = []
        for value in acs[1:]:
            curie = self._curie("uniprot", value)
            if curie is None or curie == primary:
                self.counts["secondary_accession_dropped"]["invalid"] += 1
                self.dropped.append([accession, "AC", value])
            elif curie not in secondary:
                secondary.append(curie)
        isoform_entities, links = self._isoforms(entry, protein, accession, set(acs[1:]))
        return _EntryOutput(protein, isoform_entities, links, secondary)


def _quarantine(
    line_no: int, acs: list[str], code: str, message: str, file_name: str
) -> Quarantined:
    return Quarantined(
        record_type="entity",
        record_id=f"uniprot:{acs[0]}" if acs else None,
        location=f"{file_name}:{line_no}",
        reason_codes=(code,),
        messages=(message[:2000] or code,),
        raw={"line_no": line_no, "accessions": acs[:20]},
    )


def _error_code(exc: Exception) -> str:
    if isinstance(exc, EntryError):
        return exc.code
    if isinstance(exc, ValidationError):
        return str(exc.errors()[0]["type"])
    return "invalid_record"


def normalize_uniprot(
    lines: Iterable[str],
    config: SourceConfig,
    registry: PrefixRegistry,
    manifest: SourceManifest,
) -> UniProtResult:
    """Normalize verified UniProt flat-file lines (from ``iter_verified_lines``)."""
    builder = _Builder(config, registry)
    result = UniProtResult()
    occurrences: dict[str, list[tuple[int, list[str]]]] = defaultdict(list)
    built: list[tuple[str | None, _EntryOutput]] = []
    failed: list[tuple[str | None, Quarantined]] = []
    n_input = 0
    for entry in flat.iter_entries(lines):  # parsed one at a time; outputs are kept
        n_input += 1
        acs = flat.accessions(entry)
        key = acs[0] if acs else None
        if key is not None:
            occurrences[key].append((entry.line_no, acs[:20]))
        try:
            built.append((key, builder.build(entry)))
        except ValueError as exc:  # EntryError and pydantic ValidationError
            q = _quarantine(entry.line_no, acs, _error_code(exc), str(exc), config.file_name)
            failed.append((key, q))
    duplicated = {k for k, seen in occurrences.items() if len(seen) > 1}
    outputs = [output for key, output in built if key not in duplicated]
    result.quarantine += [q for key, q in failed if key not in duplicated]
    for key in sorted(duplicated):
        for line_no, acs in occurrences[key]:
            message = "primary accession used by several entries"
            result.quarantine.append(
                _quarantine(line_no, acs, "duplicate_accession", message, config.file_name)
            )
    primaries = set(occurrences)

    primary_ids = {f"uniprot:{a}" for a in primaries}
    claims: dict[str, list[Entity]] = defaultdict(list)
    for output in outputs:
        result.entities += [output.protein, *output.isoforms]
        result.mappings += output.isoform_links
        for secondary in output.secondary:
            claims[secondary].append(output.protein)
    # Every claim is emitted: whether a secondary accession is ambiguous (several
    # claimants, or itself a primary) depends on all loaded datasets, e.g. both UniProt
    # divisions, so it is decided once by build validation (``secondary_id_shared`` /
    # ``secondary_id_is_primary``), not per file. The counts below are informational.
    ambiguous_in_file = {"shared": 0, "is_primary": 0}
    for secondary, owners in sorted(claims.items()):
        if secondary in primary_ids:
            ambiguous_in_file["is_primary"] += len(owners)
        elif len(owners) > 1:
            ambiguous_in_file["shared"] += len(owners)
        result.mappings += [builder.secondary_mapping(owner, secondary) for owner in owners]

    proteins = [e for e in result.entities if e.entity_type is EntityType.PROTEIN]
    entry_quarantine = [q for q in result.quarantine if q.record_type == "entity"]
    reasons = Counter(code for q in result.quarantine for code in q.reason_codes)
    taxa = Counter(e.taxon_id for e in proteins)
    result.coverage = {
        "note": "Adapter-level counts; `lcbkg build` validation may quarantine further "
        "records. Value-level counters cover every parsed entry.",
        "source": {
            "resource": manifest.resource,
            "release": manifest.release,
            "snapshot_id": manifest.snapshot_id,
            "adapter_version": ADAPTER_VERSION,
        },
        "entries": {
            "input": n_input,
            "accepted": len(proteins),
            "quarantined": len(entry_quarantine),
        },
        "quarantine_reasons": dict(sorted(reasons.items())),
        "entities_by_type": dict(
            sorted(Counter(e.entity_type.value for e in result.entities).items())
        ),
        "proteins_by_taxon_top": dict(taxa.most_common(10)),
        "distinct_taxa": len(taxa),
        "secondary_accessions": {
            "mapped": sum(
                1 for m in result.mappings if m.method is MappingMethod.SOURCE_SECONDARY_ID
            ),
            "ambiguous_within_file_quarantined_at_build": ambiguous_in_file,
        },
        "isoform_links": sum(1 for m in result.mappings if m.relation is MappingRelation.BROAD),
        "isoform_aliases": sum(
            1
            for m in result.mappings
            if m.method is MappingMethod.SOURCE_XREF and m.relation is MappingRelation.EXACT
        ),
        "dropped_values": sorted(builder.dropped),
        **{k: dict(sorted(v.items())) for k, v in sorted(builder.counts.items())},
    }
    return result
