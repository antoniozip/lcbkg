"""Reactome adapter, entity part: curated physical entities and pathways (S2-04a, ADR 0013).

Input is one species file indexed by :mod:`lcbkg.sources.reactome_biopax`. Rules (design
``plan/S2-04-reactome-design.md``, builder-check resolutions):

* **Curated only.** Events (``BiochemicalReaction``, ``Degradation``, ``Pathway``) whose
  comment states computational inference are set aside. An entity is emitted only if a
  curated event uses it: as a participant, as a controller of a ``Catalysis``/``Control``
  on a curated event, or recursively as a complex component or set member. Entities used
  only by set-aside events are counted (``only_inferred_use``); entities no event uses at
  all are counted (``unused``).
* **Ids** are Reactome stable ids (``reactome:R-XXX-n``). ``R-ALL-`` entities (species
  neutral) go to ``shared``.
* **Taxon** is each entity's own organism, never the file's. Species-qualified types
  without one are quarantined (``taxon_unknown``).
* ``Protein`` becomes a **proteoform**: a Reactome entity is always a located, possibly
  modified form. Its label is the display name, ``[compartment]``, and ``{MOD ids}`` when
  modified. Its ``xrefs`` hold the
  UniProt accession as cited and, for human/mouse/rat, the primary accession resolved
  through the loaded UniProt identity. This is never an identity merge.
* ``Complex`` → protein complex with the single taxon of its components (several taxa →
  ``complex_taxon_undetermined``; a component that cannot be emitted → ``complex_blocked``).
* **Sets** (``memberPhysicalEntity``) are classes of alternatives typed by their members'
  kind when all members share it: protein forms → protein family, complexes → protein
  complex, genes → gene, RNAs → RNA, chemicals → chemical entity (user decision
  2026-12-13, option A); sets mixing kinds → ``mixed_entity_set``.
* ``SmallMolecule`` with a ChEBI xref is not emitted (``chebi_ids`` maps it to its ChEBI id;
  the ChEBI dataset owns chemicals); with only GtoP/PubChem ids it becomes a Reactome-local
  chemical entity. ``Dna`` → gene, ``Rna`` → RNA.
* Curator names (``author`` values, credit comments) are never read into records.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from lcbkg.contracts import Entity, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.vocab import EntityType, OntologicalLevel
from lcbkg.sources.reactome_biopax import BioPaxDoc
from lcbkg.sources.signor_entities import Identity
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "reactome-biopax/0.1.0"
EVENT_CLASSES = ("BiochemicalReaction", "Degradation")
ENTITY_CLASSES = ("Protein", "Complex", "SmallMolecule", "Dna", "Rna", "PhysicalEntity")
RESOLVED_TAXA = frozenset({"NCBITaxon:9606", "NCBITaxon:10090", "NCBITaxon:10116"})
#: Entity type of a homogeneous set by member kind (chemical sets handled separately).
_SET_TYPES = {
    "protein": EntityType.PROTEIN_FAMILY,
    "complex": EntityType.PROTEIN_COMPLEX,
    "gene": EntityType.GENE,
    "rna": EntityType.RNA,
}
_XREF_DBS = {  # BioPAX db name -> project prefix, for local chemicals, genes and RNAs
    "Guide to Pharmacology - Ligands": "iuphar.ligand",
    "PubChem Compound": "pubchem.compound",
    "ENSEMBL": "ensembl",
    "miRBase": "mirbase",
    "RNAcentral": "rnacentral",
}


@dataclass(frozen=True)
class ReactomeSnapshot:
    """The pinned BioPAX zip: config and manifest."""

    config: SourceConfig
    manifest: SourceManifest


@dataclass
class ReactomeEntities:
    """Entities of one species file, the shared ones, ChEBI mappings, quarantine, coverage."""

    entities: list[Entity] = field(default_factory=list)
    shared: list[Entity] = field(default_factory=list)
    chebi_ids: dict[str, str] = field(default_factory=dict)
    #: rdf:ID -> emitted entity id or cited ChEBI id, for every used entity that resolved.
    by_rid: dict[str, str] = field(default_factory=dict)
    #: rdf:ID -> quarantine reason code, for every used entity that did not.
    problems: dict[str, str] = field(default_factory=dict)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


class _Problem(ValueError):  # noqa: N818 - internal control flow, carries a reason code
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class _Built:
    """Outcome for one physical entity: an entity, a ChEBI id, or a problem."""

    entity: Entity | None = None
    chebi: str | None = None
    problem: _Problem | None = None
    kind: str = ""  # "protein" (protein forms), "chemical", "complex", "gene", "rna"


def _controllers(doc: BioPaxDoc, events: set[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for tag in ("Catalysis", "Control"):
        for rid in doc.of(tag):
            el = doc.get(rid)
            assert el is not None
            for target in el.all("controlled"):
                if target in events:
                    out[target].extend(el.all("controller"))
    return out


def _reach(doc: BioPaxDoc, roots: list[str]) -> set[str]:
    """Physical entities reachable from ``roots`` through components and set members."""
    seen: set[str] = set()
    todo = list(roots)
    while todo:
        rid = todo.pop()
        el = doc.get(rid)
        if rid in seen or el is None or el.tag not in ENTITY_CLASSES:
            continue
        seen.add(rid)
        todo += el.all("component") + el.all("memberPhysicalEntity")
    return seen


def _uses(doc: BioPaxDoc, events: list[str]) -> set[str]:
    controllers = _controllers(doc, set(events))
    roots: list[str] = []
    for rid in events:
        el = doc.get(rid)
        assert el is not None
        roots += el.all("left") + el.all("right") + controllers.get(rid, [])
    return _reach(doc, roots)


class _Normalizer:
    def __init__(
        self,
        doc: BioPaxDoc,
        file_name: str,
        snapshot: ReactomeSnapshot,
        proteins: Identity,
        registry: PrefixRegistry,
    ) -> None:
        self.doc = doc
        self.file_name = file_name
        self.snapshot = snapshot
        self.proteins = proteins
        self.registry = registry
        self.memo: dict[str, _Built] = {}
        self.uniprot: Counter[str] = Counter()

    def source(self, rid: str, stable: str) -> SourceRecordRef:
        return SourceRecordRef(
            source_name=self.snapshot.config.resource,
            source_version=self.snapshot.config.release,
            record_id=stable,
            raw_record_pointer=f"{self.snapshot.config.file_name}:{self.file_name}#{rid}",
        )

    def entity(
        self,
        rid: str,
        etype: EntityType,
        label: str | None,
        taxon: str | None = None,
        xrefs: tuple[str, ...] = (),
    ) -> Entity:
        stable = self.doc.stable_id(rid)
        if stable is None:
            raise _Problem("missing_stable_id", f"{rid} has no Reactome stable id")
        return Entity(
            schema_version=SCHEMA_VERSION,
            entity_id=f"reactome:{stable}",
            entity_type=etype,
            ontological_level=OntologicalLevel.CLASS,
            taxon_id=taxon,
            label=label,
            xrefs=tuple(sorted(set(xrefs))),
            sources=(self.source(rid, stable),),
        )

    def _label(self, rid: str, mods: list[str] | None = None) -> str | None:
        el = self.doc.get(rid)
        assert el is not None
        name = el.first("displayName")
        location = self.doc.get(el.first("cellularLocation") or "")
        term = location.first("term") if location is not None else None
        label = f"{name} [{term}]" if name and term else name
        if label and mods:
            label = f"{label} {{{','.join(mods)}}}"
        return label

    def _xrefs(self, ref_rid: str | None, dbs: dict[str, str]) -> list[str]:
        out = []
        for db, prefix in dbs.items():
            for value in self.doc.xrefs(ref_rid, db) if ref_rid else []:
                curie = f"{prefix}:{value}"
                if self.registry.check(curie) is None:
                    out.append(curie)
        return out

    def _uniprot(self, ref_rid: str | None, taxon: str) -> list[str]:
        cited = [f"uniprot:{a}" for a in self.doc.xrefs(ref_rid, "UniProt")] if ref_rid else []
        cited += [
            f"uniprot.isoform:{a}"
            for a in (self.doc.xrefs(ref_rid, "UniProt Isoform") if ref_rid else [])
        ]
        out = list(cited)
        for curie in cited:
            if taxon not in RESOLVED_TAXA:
                self.uniprot["not_attempted"] += 1
                continue
            found = self.proteins.resolve(curie)
            self.uniprot[found.how] += (
                1  # primary/secondary, or why not: unresolved/ambiguous/obsolete
            )
            if found.entity is not None:
                out.append(found.entity.entity_id)
        return out

    def build(self, rid: str) -> _Built:
        if rid in self.memo:
            return self.memo[rid]
        self.memo[rid] = _Built(problem=_Problem("cycle", f"{rid} contains itself"))
        try:
            built = self._build(rid)
        except _Problem as problem:
            built = _Built(problem=problem)
        self.memo[rid] = built
        return built

    def _build(self, rid: str) -> _Built:
        el = self.doc.get(rid)
        assert el is not None
        if el.all("memberPhysicalEntity"):
            return self._set(rid)
        ref = el.first("entityReference")
        if el.tag == "Protein":
            taxon = self._taxon(rid)
            mods = self.doc.modifications(rid)
            xrefs = tuple(self._uniprot(ref, taxon))
            ent = self.entity(rid, EntityType.PROTEOFORM, self._label(rid, mods), taxon, xrefs)
            return _Built(entity=ent, kind="protein")
        if el.tag == "Complex":
            return self._complex(rid)
        if el.tag in ("SmallMolecule", "PhysicalEntity"):
            chebi = (self.doc.xrefs(ref, "ChEBI") if ref else []) or self.doc.xrefs(rid, "ChEBI")
            if chebi:
                return _Built(chebi=sorted(chebi)[0], kind="chemical")
            local = self._xrefs(
                ref, {k: v for k, v in _XREF_DBS.items() if "Compound" in k or "Ligand" in k}
            )
            if el.tag == "SmallMolecule" and local:
                ent = self.entity(
                    rid, EntityType.CHEMICAL_ENTITY, self._label(rid), None, tuple(local)
                )
                return _Built(entity=ent, kind="chemical")
            raise _Problem(
                "unsupported_physical_entity", f"{rid} ({el.tag}) has no ChEBI/GtoP/PubChem id"
            )
        if el.tag in ("Dna", "Rna"):
            etype = EntityType.GENE if el.tag == "Dna" else EntityType.RNA
            xrefs = tuple(
                self._xrefs(
                    ref,
                    {
                        k: v
                        for k, v in _XREF_DBS.items()
                        if k in ("ENSEMBL", "miRBase", "RNAcentral")
                    },
                )
            )
            ent = self.entity(rid, etype, self._label(rid), self._taxon(rid), xrefs)
            return _Built(entity=ent, kind="gene" if el.tag == "Dna" else "rna")
        raise _Problem("unsupported_physical_entity", f"{rid} ({el.tag})")

    def _taxon(self, rid: str) -> str:
        taxon = self.doc.taxon(rid)
        if taxon is None:
            raise _Problem("taxon_unknown", f"{rid} states no organism")
        return taxon

    def _parts_taxa(self, parts: list[str], code: str) -> set[str]:
        taxa: set[str] = set()
        for part in parts:
            built = self.build(part)
            if built.problem is not None:
                raise _Problem(code, f"part {part}: {built.problem.code}")
            if built.entity is not None and built.entity.taxon_id:
                taxa.add(built.entity.taxon_id)
        return taxa

    def _complex(self, rid: str) -> _Built:
        el = self.doc.get(rid)
        assert el is not None
        taxa = self._parts_taxa(el.all("component"), "complex_blocked")
        if len(taxa) != 1:
            code = "complex_taxon_undetermined" if taxa else "taxon_unknown"
            raise _Problem(code, f"{rid}: component taxa {sorted(taxa)}")
        ent = self.entity(rid, EntityType.PROTEIN_COMPLEX, self._label(rid), next(iter(taxa)))
        return _Built(entity=ent, kind="complex")

    def _set(self, rid: str) -> _Built:
        el = self.doc.get(rid)
        assert el is not None
        members = el.all("memberPhysicalEntity")
        kinds = set()
        for member in members:
            built = self.build(member)
            if built.problem is not None:
                raise _Problem(
                    "mixed_entity_set"
                    if built.problem.code == "mixed_entity_set"
                    else "set_blocked",
                    f"member {member}: {built.problem.code}",
                )
            kinds.add(built.kind)
        if kinds == {"chemical"}:
            ent = self.entity(rid, EntityType.CHEMICAL_ENTITY, self._label(rid))
            return _Built(entity=ent, kind="chemical")
        if len(kinds) == 1 and (kind := next(iter(kinds))) in _SET_TYPES:
            # A homogeneous set is a class of alternatives of its members' kind (user
            # decision 2026-12-13, option A; protein sets are families, ADR 0010).
            taxa = self._parts_taxa(members, "set_blocked")
            if len(taxa) != 1:
                raise _Problem("family_taxon_undetermined", f"{rid}: member taxa {sorted(taxa)}")
            ent = self.entity(rid, _SET_TYPES[kind], self._label(rid), next(iter(taxa)))
            return _Built(entity=ent, kind=kind)
        raise _Problem("mixed_entity_set", f"{rid}: member kinds {sorted(kinds)}")


def _quarantine(norm: _Normalizer, rid: str, problem: _Problem) -> Quarantined:
    stable = norm.doc.stable_id(rid)
    return Quarantined(
        record_type="entity",
        record_id=f"reactome:{stable}" if stable else rid,
        location=f"{norm.snapshot.config.file_name}:{norm.file_name}#{rid}",
        reason_codes=(problem.code,),
        messages=(str(problem),),
    )


def normalize_entities(
    doc: BioPaxDoc,
    file_name: str,
    snapshot: ReactomeSnapshot,
    *,
    proteins: Identity,
    registry: PrefixRegistry,
) -> ReactomeEntities:
    """Entities of one species file (see the module docstring)."""
    norm = _Normalizer(doc, file_name, snapshot, proteins, registry)
    events: dict[str, dict[str, list[str]]] = {}
    for tag in (*EVENT_CLASSES, "Pathway"):
        ids = doc.of(tag)
        events[tag] = {
            "curated": [r for r in ids if not doc.is_inferred(r)],
            "inferred": [r for r in ids if doc.is_inferred(r)],
        }
    curated = [r for t in EVENT_CLASSES for r in events[t]["curated"]]
    inferred = [r for t in EVENT_CLASSES for r in events[t]["inferred"]]
    used = _uses(doc, curated)
    inferred_only = _uses(doc, inferred) - used
    result = ReactomeEntities()
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    reasons: Counter[str] = Counter()
    for tag in ENTITY_CLASSES:
        for rid in doc.of(tag):
            counts[tag]["input"] += 1
            if rid not in used:
                counts[tag]["only_inferred_use" if rid in inferred_only else "unused"] += 1
                continue
            built = norm.build(rid)
            if built.problem is not None:
                result.problems[rid] = built.problem.code
                counts[tag]["quarantined"] += 1
                reasons[built.problem.code] += 1
                result.quarantine.append(_quarantine(norm, rid, built.problem))
            elif built.entity is not None:
                result.by_rid[rid] = built.entity.entity_id
                counts[tag]["emitted"] += 1
                target = (
                    result.shared
                    if built.entity.entity_id.startswith("reactome:R-ALL-")
                    else result.entities
                )
                target.append(built.entity)
            else:  # ChEBI-referenced: the ChEBI dataset owns it; no entity is written
                stable = doc.stable_id(rid)
                if stable is None or built.chebi is None:
                    problem = _Problem("missing_stable_id", f"{rid} has no Reactome stable id")
                    result.problems[rid] = problem.code
                    counts[tag]["quarantined"] += 1
                    reasons[problem.code] += 1
                    result.quarantine.append(_quarantine(norm, rid, problem))
                else:
                    counts[tag]["chebi_mapped"] += 1
                    result.chebi_ids[stable] = built.chebi
                    result.by_rid[rid] = built.chebi
    for rid in events["Pathway"]["curated"]:
        el = doc.get(rid)
        assert el is not None
        try:
            pathway = norm.entity(rid, EntityType.BIOLOGICAL_PROCESS, el.first("displayName"))
            result.entities.append(pathway)
            result.by_rid[rid] = pathway.entity_id
        except _Problem as problem:
            result.problems[rid] = problem.code
            reasons[problem.code] += 1
            result.quarantine.append(_quarantine(norm, rid, problem))
    _finish(result, doc, events, counts, reasons, norm, file_name)
    return result


def _finish(
    result: ReactomeEntities,
    doc: BioPaxDoc,
    events: dict[str, dict[str, list[str]]],
    counts: dict[str, Counter[str]],
    reasons: Counter[str],
    norm: _Normalizer,
    file_name: str,
) -> None:
    result.entities = sorted(
        {e.entity_id: e for e in result.entities}.values(), key=lambda e: e.entity_id
    )
    result.shared = sorted(
        {e.entity_id: e for e in result.shared}.values(), key=lambda e: e.entity_id
    )
    result.quarantine.sort(key=lambda q: (str(q.record_id), q.reason_codes))
    keys = ("input", "emitted", "chebi_mapped", "quarantined", "only_inferred_use", "unused")
    result.coverage = {
        "adapter_version": ADAPTER_VERSION,
        "species_file": file_name,
        "events": {t: {k: len(v) for k, v in e.items()} for t, e in events.items()},
        "inferred_event_ids": {
            t: sorted(s for r in e["inferred"] if (s := doc.stable_id(r)))
            for t, e in events.items()
        },
        "entities": {t: {k: counts[t][k] for k in keys} for t in ENTITY_CLASSES},
        "entities_by_type": dict(
            sorted(Counter(e.entity_type.value for e in result.entities).items())
        ),
        "shared_entities": len(result.shared),
        "chebi_referenced": len(result.chebi_ids),
        "quarantine_reasons": dict(sorted(reasons.items())),
        "uniprot": {
            k: norm.uniprot[k]
            for k in (
                "primary",
                "secondary",
                "unresolved",
                "ambiguous",
                "obsolete",
                "not_attempted",
            )
        },
        "not_imported": {
            t: len(doc.of(t))
            for t in ("TemplateReaction", "TemplateReactionRegulation", "PathwayStep")
        },
    }


def chebi_seed_ids(doc: BioPaxDoc) -> set[str]:
    """Every ChEBI id cited by the file's small molecules and generic entities (raw)."""
    out: set[str] = set()
    for tag in ("SmallMolecule", "PhysicalEntity"):
        for rid in doc.of(tag):
            el = doc.get(rid)
            assert el is not None
            ref = el.first("entityReference")
            out.update(doc.xrefs(ref, "ChEBI") if ref else [])
            out.update(doc.xrefs(rid, "ChEBI"))
    return {c for c in out if c.startswith("CHEBI:")}
