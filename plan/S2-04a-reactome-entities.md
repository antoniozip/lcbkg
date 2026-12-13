# S2-04a Reactome parser and entities Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pin Reactome 98 BioPAX, parse each species file in one streaming pass, separate curated from computationally inferred events, and normalize the physical entities and pathways that curated events use.

**Architecture:**
- `sources/reactome_biopax.py` streams one species OWL file from the verified zip with `xml.etree.ElementTree.iterparse`. It keeps a compact index `{rdf:ID: Element(tag, props)}` and exposes typed lookups (stable id, organism taxon, GO compartment, xrefs by db, comments).
- `sources/reactome.py` turns the curated part into entities: proteoforms, complexes, sets, Reactome-local chemicals, genes, RNAs and pathways, with full accounting.
- Events, complex and set membership and pathway membership are S2-04b.

**Tech Stack:** Python 3.11 stdlib XML streaming, pydantic contracts, pytest.

**Spec:** `plan/S2-04-reactome-design.md` (approved 2026-12-13, including its builder-check resolutions).

## Global Constraints

- **Snapshot:** Reactome release 98, `https://download.reactome.org/98/biopax.zip`, sha256 `5ff50502d2a35e42887dae29a1636491faaeec7bea23d4b7371584f1eb7885f3`, 165125074 bytes, CC0 (attribution encouraged). The release number comes from ContentService `data/database/version` (98, checked 2026-12-13).
- **Inferred** = an event with a comment containing "computationally inferred from an event that has been demonstrated in another species". Such events are set aside and counted per species, with sorted id lists.
- **Taxon** comes from each entity's own organism (its `BioSource` NCBI Taxonomy xref → `NCBITaxon:<n>`), never from the file. A species-qualified type without one is quarantined (`taxon_unknown`).
- **No person names in output.** `author` values and the `Authored/Reviewed/Edited:` comments are dropped and counted.
- **Ids:**
  - entities use the Reactome stable id, `reactome:<R-XXX-n>` (prefix registered; pattern `^R-[A-Z]{3}-\d+(-\d+)?(\.\d+)?$`);
  - the version suffix (`idVersion`) is not part of the id;
  - entities with an `R-ALL-` id go to the shared dataset.
- **Deterministic output**, independent of element order. Streaming, with peak memory measured for the human file.
- Branch `feature/s2-04a-reactome-entities` from master `6523778`.

## Rulings made while planning

1. **One indexing pass, not a two-pass stream.** BioPAX references point forward (entities name xrefs defined later), so a single pass builds a compact index and resolution happens afterwards. A full RDF graph is never built. Cost if wrong: memory, which is measured on the human file in Task 4.
2. **ChEBI-referenced small molecules are not emitted as entities.** Their ChEBI id is recorded for S2-04b participants and for the ChEBI re-seed (a `chebi_ids()` helper on the parse). Reactome-local chemical entities exist only for GtoP- or PubChem-only molecules.
3. **The entity "used" set** = physical entities reachable from curated events (participants, controllers, and recursively complex components and set members) plus the curated pathways. An entity used only by set-aside events is counted (`only_inferred_use`) and not emitted.

## Review Focus

1. A mouse file with one curated and one inferred event emits the curated event's entities only, and counts the other.
2. A host–pathogen complex (components of two taxa) is quarantined, never given the file's species.
3. A set mixing proteins and a small molecule is quarantined (`mixed_entity_set`); a protein-only set is a protein family; a chemical-only set is a chemical entity.
4. A human proteoform whose UniProt accession is secondary keeps the primary in `xrefs` and the cited one in provenance; an unresolved accession stays as cited and is counted.
5. Shuffled element order gives identical output.

---

### Task 1: Snapshot and prefix

**Files:**
- Create: `configs/sources/reactome.toml`.
- Modify: `scripts/extract_prefixes.py` (add `iuphar.ligand`), regenerated `ontologies/prefixes/bioregistry_subset.json` and `manifest.jsonl`.
- Test: `tests/unit/validate/test_prefixes_ids.py` (`iuphar.ligand:1755` valid; `reactome:R-HSA-109581` valid; `reactome:R-HSA-109581.3` valid but the adapter never emits a version).

- [ ] **Step 1:** Write the failing prefix test. Run it: FAIL (unknown prefix).
- [ ] **Step 2:** Add the prefix to the script. Regenerate on the workstation with Bioregistry 0.16.1 (the version pinned in the manifest). Run the test: PASS. `git diff` shows only the added entry.
- [ ] **Step 3:** Write the config: resource `Reactome`, release `98`, file `biopax.zip`, licence `CC0-1.0`, `redistribution = "permitted"`. The citation must be verified via PubMed before pinning. Limitations: curated events only; inferred events counted; other-species proteins Reactome-local. Run `source fetch` on the workstation: `ok:`.
- [ ] **Step 4: Commit** `feat(sources): pinned Reactome 98 BioPAX snapshot and iuphar.ligand prefix`.

### Task 2: Streaming BioPAX parser

**Files:**
- Create: `src/lcbkg/sources/reactome_biopax.py`, `scripts/cut_reactome_fixture.py`, `tests/fixtures/reactome/` (`Homo_sapiens_mini.owl`, `Mus_musculus_mini.owl`, `README.md`), `tests/unit/sources/test_reactome_biopax.py`.

**Interfaces:**

```python
@dataclass(frozen=True)
class Element:
    tag: str                                  # BioPAX class, e.g. "Protein"
    props: tuple[tuple[str, str], ...]        # (property, value); resource refs keep "#ID"
    def all(self, prop: str) -> list[str]: ...
    def first(self, prop: str) -> str | None: ...

class BioPaxDoc:
    def __init__(self, elements: dict[str, Element]) -> None: ...
    def of(self, tag: str) -> list[str]                       # sorted rdf:IDs of a class
    def stable_id(self, rid: str) -> str | None               # "R-HSA-109581" from a Reactome UnificationXref
    def xrefs(self, rid: str, db: str) -> list[str]           # ids of UnificationXrefs with that db
    def taxon(self, rid: str) -> str | None                   # NCBITaxon:<n> via organism / entityReference.organism
    def compartment(self, rid: str) -> str | None             # GO id of cellularLocation
    def comments(self, rid: str) -> list[str]
    def is_inferred(self, rid: str) -> bool
    def publications(self, rid: str) -> list[str]             # pubmed:<n> from PublicationXref db Pubmed

def parse_biopax(stream: IO[bytes]) -> BioPaxDoc: ...
def species_members(zip_bytes: bytes) -> list[str]: ...        # sorted *.owl names
def open_member(zip_bytes: bytes, name: str) -> IO[bytes]: ...
```

- [ ] **Step 1: Cut fixtures.** `cut_reactome_fixture.py` copies elements reachable from given event and pathway ids, following every `rdf:resource`.
  - **Human:** an AMPK reaction with `Catalysis` and a `Control`; a pathway containing it; one set of each kind (protein-only, chemical-only, mixed); a host–pathogen complex (found with a recon query); a proteoform with a `ModificationFeature`.
  - **Mouse:** one curated and one inferred event.
  - Real elements are copied verbatim; the README records ids and provenance (release 98, CC0).
- [ ] **Step 2: Write failing tests.**
  - stable id, taxon (protein via reference, complex none), compartment GO id, xrefs by db (UniProt, ChEBI);
  - `is_inferred` true/false on the mouse pair; publications;
  - `of()` sorted; parsing a shuffled copy gives an equal index;
  - a malformed file raises `ValueError`.
- [ ] **Step 3–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(sources): streaming Reactome BioPAX parser and fixtures`.

### Task 3: Entity normalization

**Files:**
- Create: `src/lcbkg/sources/reactome.py`, `tests/unit/sources/test_reactome.py`.

**Interfaces:**

```python
ADAPTER_VERSION = "reactome-biopax/0.1.0"


@dataclass
class ReactomeEntities:
    entities: list[Entity]  # species dataset
    shared: list[Entity]  # R-ALL entities
    evidence: list[Evidence]  # one per entity with annotations (modifications, fragments)
    chebi_ids: dict[str, str]  # Reactome PE stable id -> CHEBI id (for S2-04b participants)
    quarantine: list[Quarantined]
    coverage: dict[str, Any]


def normalize_entities(
    doc: BioPaxDoc,
    species: str,
    snapshot: ReactomeSnapshot,
    *,
    proteins: Identity,
    registry: PrefixRegistry,
) -> ReactomeEntities: ...
def chebi_seed_ids(doc: BioPaxDoc) -> set[str]: ...
```

Rules (design resolutions 1–5, 7–10):
- **Protein → proteoform:**
  - taxon from its reference organism;
  - label = `displayName` plus compartment term in brackets;
  - xrefs = UniProt or UniProt-isoform accession, resolved through `proteins` for human/mouse/rat (secondary → primary, with the cited id in evidence annotations);
  - modification and fragment features as evidence annotations (`modification` = MOD id from the vocabulary xref, plus the site; `fragment` = begin–end).
- **Complex → protein complex:** taxon = the single taxon of its species-qualified components (recursive); several taxa → `complex_taxon_undetermined`; any component not emittable → `complex_blocked`.
- **Set (`memberPhysicalEntity`):** protein forms only → protein family; chemicals only → chemical entity; otherwise → `mixed_entity_set`.
- **SmallMolecule:**
  - with a ChEBI xref → recorded in `chebi_ids`, not emitted;
  - with GtoP or PubChem only → Reactome-local chemical entity with `iuphar.ligand:` / `pubchem.compound:` xrefs;
  - with none → `unsupported_physical_entity`.
- **Dna → gene, Rna → RNA,** taxon from the reference organism, Ensembl/miRBase/RNAcentral xrefs that pass the registry.
- **Generic `PhysicalEntity` without members:** a ChEBI xref → chemical id; otherwise `unsupported_physical_entity`.
- **Pathway** (curated) → biological-process entity, label = `displayName`.
- **Sources:**
  - source record id = stable id, raw pointer `biopax.zip:<file>#<rdf:ID>`;
  - `R-ALL-` ids go to `shared`;
  - only entities in the used set are emitted.
- **Coverage:** per class input / emitted / quarantined (by reason) / only_inferred_use; events {curated, inferred} per class; persons_dropped; uniprot {primary, secondary, unresolved, not_attempted}.

- [ ] **Step 1: Write failing tests** for each Review Focus item plus:
  - proteoform label and xrefs;
  - complex taxon;
  - shared R-ALL routing;
  - pathway entity;
  - an entity used only by an inferred event is not emitted;
  - accounting adds up per class;
  - output validates (with a synthetic UniProt identity).
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(sources): Reactome entity normalization`.

### Task 4: Integration and docs

**Files:**
- Create: `tests/integration/test_reactome_real.py`, `docs/sources/reactome.md` (draft: snapshot, parse counts, entity rules), `docs/adr/0013-reactome-pathways-and-reactions.md` (proposed; entity decisions; event decisions follow in S2-04b).

- [ ] **Step 1: Measure.** On the workstation (detached), parse all 15 species and normalize entities against the UniProt datasets. Record per-species counts, peak memory and time.
- [ ] **Step 2: Write the integration test** pinning per-species reaction counts (curated / inferred), entity counts by type, quarantine by reason, and 0 person names in output.
- [ ] **Step 3:** Docs from the measured numbers. Run `sh temp/verify.sh`: all pass.
- [ ] **Step 4: Commit** `feat(sources): Reactome entity counts, ADR 0013 draft and source contract`.
