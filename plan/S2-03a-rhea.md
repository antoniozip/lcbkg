# S2-03a Rhea adapter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Normalize pinned Rhea release 143 into canonical reaction events, Rhea generic/polymer compound entities, has-part axioms, catalysis assertions and evidence, with full accounting.

**Architecture:** `sources/rhea_rdf.py` parses the RDF/XML with rdflib into plain dataclasses (no canonical records). `sources/rhea.py` turns parsed reactions into records, resolving ChEBI references against a chemistry `Identity`. `sources/rhea_catalysis.py` turns `rhea2uniprot_sprot.tsv` rows into `capable of` assertions, resolving proteins against the UniProt `Identity`. The CLI wires the three pinned snapshots together like SIGNOR does.

**Tech Stack:** Python 3.11, pydantic v2, rdflib (already a dependency), pytest; runs on the workstation via `temp/verify.sh`.

**Spec:** `plan/S2-03-rhea-chebi-design.md` (approved 2026-12-12).

## Global Constraints

- AGENTS.md invariants. Never write RO, GO or ChEBI ids from memory; predicates come from the registry by label.
- Rhea release 143 (2026-11-04), licence CC BY 4.0. Files: `rdf/rhea.rdf.gz` (sha256 `8f858aff8d984d8e882b90fac0d81d6980589fb819b460da388ccb796195fa25`, 8875804 bytes), `tsv/rhea-directions.tsv` (`daeb374f4327c38808006613ca8bbef56d048f907a09ab9c55038baba2cf94f9`, 456168), `tsv/rhea2uniprot_sprot.tsv` (`2f15e14aeb1a8b98e9e6a9bb654e244999e59063cd77bf04eed8965d7191d1c7`, 8921353). Pinned from `https://ftp.expasy.org/databases/rhea/` (current release dir; the archival copy is `old_releases/143.tar.bz2`).
- Only `Approved` master reactions are imported. `Preliminary` and `Obsolete` are filtered and counted.
- Rhea context is unknown: `Context()` empty on every event. The master reaction direction is `unknown`. Side L → role `reactant`, side R → role `product`, no direction implied.
- Every input reaction and every catalysis row is accounted for: input = accepted + filtered + quarantined (+ collapsed for catalysis).
- Output is deterministic: records sorted, independent of RDF triple order and TSV row order.
- Commit messages: Conventional Commits, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Branch `feature/s2-03a-rhea` from master `059657d`.

## Rulings made while planning (deviations from the design, to ledger)

1. **The real Rhea normalize run moves to S2-03b.** Rhea normalization needs the ChEBI dataset as its chemistry identity (version-skew rule), and ChEBI's seeds come from Rhea. The cycle is broken the same way as for SIGNOR: ChEBI seeds are read from the Rhea *raw* parse. Order: Rhea parse → ChEBI → Rhea normalize → SIGNOR normalize. In S2-03a, normalization is tested on fixtures. The opt-in integration test runs the parser on the pinned release and checks the recon counts. Cost if wrong: a real-data surprise in normalization appears one branch later.
2. **Catalysis predicate is RO:0002215 *capable of*, resolved by label.** The pinned RO lists "catalyzes" as an alternative term of *enables* (RO:0002327), but *enables* means the activity is realised. Rhea/UniProt state an enzyme's capability, not an occurrence in a context. Its range gains `reaction` and `transport_event`. Cost if wrong: one predicate swap and a registry regeneration.
3. **Schema 0.2.0 with read compatibility.** `SchemaVersion` accepts `"0.1.0"` and `"0.2.0"`. New records are written as 0.2.0. A 0.1.0 reaction event may not carry `location_side`. Existing normalized datasets stay valid without re-normalization. Cost if wrong: mixed-version stores need a rule later.
4. **Rhea compound prefix `rheacomp` (project-local).** No Rhea-compound prefix exists in Bioregistry 0.16.1 (checked 2026-12-12). Local id = Rhea compound number (`rheacomp:10594`), and the Rhea accession (`GENERIC:10594`) is the source record id. Cost if wrong: an id migration if Bioregistry adds one.
5. **Symbolic coefficients and cited-id rewrites are kept as evidence `source_annotations`.** No new contract field. Names `coefficient:<entity_id>` (value as stated, e.g. `N`) and `cited_id:<primary>` (value = the cited secondary id).
6. **Polymer `underlyingChebi` goes to `Entity.xrefs`** (as asserted by the source, not identity). Generic reactive parts become `OntologyRelation` existential restrictions with `has part`, whose domain gains `chemical_entity`.

## Review Focus

1. A transport reaction with the same compound on both sides and both locations (Na+ out reactant, Na+ in product) yields distinct participants, no `duplicate_participant`.
2. A reaction whose ChEBI participant resolves only through a secondary id is rewritten to the primary id and the cited id is kept; an obsolete or ambiguous one quarantines the whole reaction.
3. A symbolic coefficient (`N`, `2n`) on a reaction Rhea marks balanced yields `balance_status` unknown, never `balanced`.
4. A catalysis row whose `MASTER_ID` disagrees with `rhea-directions.tsv` is quarantined, never remapped.
5. Shuffled RDF triples and shuffled TSV rows give byte-identical output.

---

### Task 1: Contract — transport side and schema 0.2.0

**Files:**
- Modify: `src/lcbkg/contracts/base.py` (SCHEMA_VERSION, SchemaVersion), `src/lcbkg/contracts/reaction.py`, `src/lcbkg/store/rdf.py` (round-trip of the new field), generated `schemas/0.2.0/*`, `ontologies/shapes/lcbkg-0.2.0.shapes.ttl`, data dictionary.
- Test: `tests/unit/contracts/test_reaction_side.py`, existing RDF round-trip tests.

**Interfaces:**
- Produces: `Participant.location_side: Literal["in", "out"] | None = None` (description: "Relative membrane side as stated by the source; not a compartment."). Duplicate key `(entity_id, role, compartment_id, location_side)`. Invariant code `field_not_in_schema_version` when a `"0.1.0"` event has any `location_side`.

- [ ] **Step 1: Write failing tests**

```python
def test_same_compound_both_sides_and_locations_is_not_duplicate(): ...  # Na+ out reactant, Na+ in product, and Na+ out + Na+ in both reactant -> valid
def test_v010_event_with_side_is_rejected():  # schema_version="0.1.0", one participant side "in"
    with pytest.raises(ValidationError, match="field_not_in_schema_version"): ...
def test_v010_event_without_side_still_valid(): ...
def test_side_round_trips_through_rdf(): ...  # canonical -> RDF -> canonical keeps location_side
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/contracts/test_reaction_side.py -q`. Expected: FAIL (unknown field / no error).
- [ ] **Step 3: Implement** the field, validator, version bump and RDF mapping (follow how `compartment_id` is mapped in `store/rdf.py`; the side gets its own project predicate in the same namespace as the other participant properties). Run `uv run lcbkg schema export` to write `schemas/0.2.0/`, shapes and data dictionary; keep `schemas/0.1.0/` as the historical version.
- [ ] **Step 4: Run** the new tests and the full unit suite: `uv run pytest -m "not integration" -q`. Expected: PASS. Fix tests that hard-code `"0.1.0"` only where they mean "current version" (use `SCHEMA_VERSION`); fixtures under `tests/fixtures/synthetic_v0_1/` stay 0.1.0 (they now test read compatibility).
- [ ] **Step 5: Run** `uv run lcbkg schema export --check`. Expected: up to date.
- [ ] **Step 6: Commit** `feat(contracts): transport side on reaction participants, schema 0.2.0`.

### Task 2: Registry groundwork — prefix, predicates, chemistry identity

**Files:**
- Modify: `ontologies/prefixes/local_prefixes.json`, `ontologies/predicates/lcbkg_predicates.spec.toml`, regenerated `ontologies/predicates/lcbkg_predicates.jsonl` + `manifest.jsonl`, `src/lcbkg/sources/signor_entities.py` (`Identity`).
- Test: `tests/unit/validate/` (prefix), `tests/unit/sources/test_predicates.py`, `tests/unit/sources/test_identity.py` (new).

**Interfaces:**
- Produces: local prefix `rheacomp`, pattern `^\d+$`, `release_allowed: true`, `uri_prefix: "urn:lcbkg:rheacomp:"`, description citing ADR 0012. `capable of` range adds `reaction`, `transport_event`; `has part` domain adds `chemical_entity`. `Identity.from_records(entities, mappings, entity_types: frozenset[EntityType] = PROTEIN_TYPES)` and `Identity.load(directories, entity_types=PROTEIN_TYPES)`; `Identity.resolve` returns `how="obsolete"` with `entity=None` for an obsolete entity.

- [ ] **Step 1: Write failing tests**

```python
def test_rheacomp_curie_is_valid_and_release_allowed(): ...      # "rheacomp:10594" passes PrefixRegistry; "rheacomp:GENERIC:1" fails
def test_capable_of_accepts_reaction_objects(): ...             # registry entry for label "capable of" has reaction, transport_event in range_types
def test_has_part_accepts_chemical_subjects(): ...
def test_identity_indexes_requested_types_only(): ...           # chemical entity indexed with entity_types={CHEMICAL_ENTITY}, protein ignored
def test_identity_obsolete_entity_does_not_resolve():
    assert Identity.from_records([obsolete_chem], [], entity_types=CHEM).resolve("CHEBI:1").how == "obsolete"
def test_identity_default_is_unchanged_for_proteins(): ...      # existing SIGNOR behaviour
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_identity.py tests/unit/sources/test_predicates.py tests/unit/validate -q`. Expected: FAIL.
- [ ] **Step 3: Implement**; regenerate the registry with `uv run lcbkg predicates resolve` (on the workstation, pinned RO present).
- [ ] **Step 4: Run** the same tests, then `uv run lcbkg predicates resolve --check` and the full unit suite. Expected: PASS; 38 predicates up to date.
- [ ] **Step 5: Commit** `feat(sources): rheacomp prefix, catalysis and has-part ranges, typed identity`.

### Task 3: Snapshot configs and RDF parser

**Files:**
- Create: `configs/sources/rhea.toml` (resource `Rhea`, file `rhea.rdf.gz`, `compression = "gzip"`), `configs/sources/rhea_directions.toml` (resource `Rhea-directions`), `configs/sources/rhea2uniprot_sprot.toml` (resource `Rhea-UniProt-SwissProt`); all release `143`, values from Global Constraints, `limitations` naming the context-free chemistry, the master-only scope and the pinning from the current-release directory.
- Create: `src/lcbkg/sources/rhea_rdf.py`, `scripts/cut_rhea_fixture.py`, `tests/fixtures/rhea/rhea_mini.rdf`, `tests/fixtures/rhea/rhea_directions_mini.tsv`, `tests/fixtures/rhea/rhea2uniprot_mini.tsv`, `tests/fixtures/rhea/README.md` (provenance: cut from release 143 by the script, CC BY 4.0).
- Test: `tests/unit/sources/test_rhea_rdf.py`.

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class RheaCompound:
    number: str            # rh:id, e.g. "3484"
    accession: str         # "CHEBI:57540" | "GENERIC:10594" | "POLYMER:12833"
    kind: str              # "SmallMolecule" | "GenericPolypeptide" | "GenericPolynucleotide" | "Polymer"
    name: str | None
    chebi: str | None      # rh:chebi or rh:underlyingChebi as "CHEBI:n"
    reactive_parts: tuple[str, ...]  # sorted unique "CHEBI:n"

@dataclass(frozen=True)
class RheaParticipant:
    compound: RheaCompound
    side: Literal["L", "R"]
    coefficient: str       # "1".."40" | "N" | "2n" | "N+1" | "N-1"
    location: Literal["in", "out"] | None

@dataclass(frozen=True)
class RheaReaction:
    rhea_id: str           # master id digits
    status: str            # "Approved" | "Preliminary" | "Obsolete"
    is_transport: bool | None
    is_balanced: bool | None
    equation: str | None
    citations: tuple[str, ...]          # sorted PubMed ids (digits)
    participants: tuple[RheaParticipant, ...]  # sorted (side, accession, location)

@dataclass
class RheaParse:
    reactions: list[RheaReaction]       # sorted by int(rhea_id)
    problems: list[tuple[str, str]]     # (rhea_id, reason_code), sorted
    hierarchy_links: int                # master -> master subClassOf count (not imported)

def parse_rhea_rdf(data: bytes) -> RheaParse: ...   # data = uncompressed RDF/XML
def seed_chebi_ids(parse: RheaParse) -> set[str]: ... # every CHEBI id cited (participants, chebi, reactive parts) of Approved reactions; used by S2-03b
```

Coefficient from the property linking side → participant: `contains<digits>` → digits, `containsN` → `N`, `contains2n` → `2n`, `containsNplus1` → `N+1`, `containsNminus1` → `N-1`; any other `contains…` except plain `contains` → problem `unknown_coefficient_property`. A compound class outside the four kinds → problem `unknown_compound_class`. A master reaction without both sides → `missing_side`.

- [ ] **Step 1: Write** `scripts/cut_rhea_fixture.py` (takes the pinned rdf.gz path and reaction ids; writes the subgraph reachable from those master reactions as RDF/XML) and cut the fixture on the workstation from `temp/rhea-recon/rhea.rdf.gz`. Include at least: RHEA:10736 (simple, with citations); one transport reaction with the same compound in and out; one with `containsN`; one with a GenericPolypeptide; one with a Polymer; one Preliminary; one Obsolete; one with `isChemicallyBalanced=false`; one with a master → master `subClassOf`. Cut matching directions and catalysis rows (plus one hand-made row with a wrong `MASTER_ID`, marked in the README as synthetic).
- [ ] **Step 2: Write failing tests**

```python
def test_parses_simple_reaction():  # RHEA:10736: Approved, not transport, balanced, 5 participants, NAD(+) CHEBI:57540 on L, coefficient "1"
def test_symbolic_coefficient_is_kept_as_stated(): ...   # "N"
def test_transport_locations(): ...                      # same accession, locations "in" and "out"
def test_generic_compound_has_reactive_parts_and_no_chebi(): ...
def test_polymer_carries_underlying_chebi(): ...
def test_statuses_counted_not_dropped(): ...             # Preliminary and Obsolete present in reactions
def test_hierarchy_links_counted(): ...
def test_unknown_coefficient_property_is_a_problem(): ...  # synthetic RDF string with rh:contains2x
def test_parse_is_order_independent(): ...               # triples re-serialized in shuffled order -> equal RheaParse
def test_seed_ids_cover_approved_only(): ...
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/sources/test_rhea_rdf.py -q`. Expected: FAIL (module missing).
- [ ] **Step 4: Implement** `rhea_rdf.py` (rdflib `Graph().parse(data=..., format="xml")`; a master reaction is a subject that is `rdfs:subClassOf rh:Reaction` and whose id is digits).
- [ ] **Step 5: Run** the tests. Expected: PASS.
- [ ] **Step 6: Fetch** the three snapshots on the workstation: `uv run lcbkg source fetch --config configs/sources/<each>.toml`. Expected: `ok:` for each.
- [ ] **Step 7: Commit** `feat(sources): pinned Rhea 143 snapshots and RDF parser`.

### Task 4: Reaction normalization

**Files:**
- Create: `src/lcbkg/sources/rhea.py`.
- Test: `tests/unit/sources/test_rhea.py`.

**Interfaces:**
- Consumes: `RheaParse` (Task 3); `Identity` with `entity_types` (Task 2); `Participant.location_side` (Task 1).
- Produces:

```python
ADAPTER_VERSION = "rhea/0.1.0"

@dataclass(frozen=True)
class RheaSnapshot:          # one pinned file: config + manifest
    config: SourceConfig
    manifest: SourceManifest

@dataclass
class RheaResult:
    events: list[ReactionEvent]
    entities: list[Entity]              # rheacomp generic/polymer compounds
    relations: list[OntologyRelation]   # generic -> has part -> reactive-part ChEBI
    assertions: list[Assertion]         # filled by Task 5
    evidence: list[Evidence]
    quarantine: list[Quarantined]
    coverage: dict[str, Any]

def normalize_reactions(parse: RheaParse, rdf: RheaSnapshot, *, chemistry: Identity,
                        registry: PrefixRegistry, predicates: PredicateRegistry) -> RheaResult: ...
```

Rules: `event_id = "rhea:<id>"`; `event_type` transport if `is_transport` else biochemical reaction; `epistemic_status` imported_curated; one `Evidence` per event (source record id `RHEA:<id>`, raw pointer `rhea.rdf.gz:<id>`, `publication_ids` `pubmed:<n>`, extraction database_import, review source_curated, licence from config, annotations from Ruling 5). Integer coefficient → `stoichiometry`; symbolic → null + annotation. `balance_status`: `balanced` if Rhea true and all coefficients known, `unbalanced` if Rhea false, else `unknown`. SmallMolecule participants resolve through `chemistry`: primary → as is; secondary → rewritten + `cited_id` annotation; obsolete/ambiguous/unresolved → whole reaction quarantined with `unresolved_identifier` (message names the id and `how`). Generic/polymer compounds → `Entity(entity_id="rheacomp:<number>", entity_type=chemical_entity, ontological_level=class, label=name, xrefs=(underlying ChEBI,) for polymers, sources=(SourceRecordRef(record_id=<accession>, raw_record_pointer="rhea.rdf.gz:Compound_<number> (<kind>)"),))`, emitted once even if used by many reactions; reactive parts → `OntologyRelation` existential restriction with the registry's `has part` id. Coverage: `reactions {input, accepted, filtered_preliminary, filtered_obsolete, quarantined}`, `chemistry {primary, secondary, obsolete, ambiguous, unresolved}`, `compounds {small_molecule, generic_polypeptide, generic_polynucleotide, polymer}`, `symbolic_coefficients`, `hierarchy_links_not_imported`, `parse_problems`.

- [ ] **Step 1: Write failing tests** on the fixture with a test chemistry `Identity` built in the test (labelled synthetic) that contains the fixture's ChEBI ids, one as a secondary id of another, one obsolete:

```python
def test_simple_reaction_event(): ...          # rhea:10736, direction unknown, empty context, 5 participants, roles by side, balanced
def test_symbolic_coefficient_unknown_balance_and_annotation(): ...
def test_transport_event_sides(): ...          # event_type transport, location_side in/out, compartment_id None
def test_secondary_chebi_rewritten_with_cited_id(): ...
def test_obsolete_chebi_quarantines_reaction(): ...   # reason unresolved_identifier
def test_generic_compound_entity_and_has_part(): ...
def test_polymer_entity_xref(): ...
def test_preliminary_and_obsolete_filtered_and_counted(): ...
def test_accounting_adds_up(): ...             # input == accepted + filtered_* + quarantined
def test_evidence_carries_pubmed_citations(): ...
def test_output_is_deterministic(): ...        # two runs, records equal and sorted
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_rhea.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `rhea.py` (records built with placeholders and `with_minted_id`, as in `signor.py`).
- [ ] **Step 4: Run** the tests. Expected: PASS. Also validate the fixture output with `validate_dataset` (only external-reference warnings for ChEBI/UniProt ids).
- [ ] **Step 5: Commit** `feat(sources): Rhea reaction normalization`.

### Task 5: Catalysis assertions

**Files:**
- Create: `src/lcbkg/sources/rhea_catalysis.py`.
- Test: `tests/unit/sources/test_rhea_catalysis.py`.

**Interfaces:**
- Consumes: `RheaResult` events (Task 4), protein `Identity`.
- Produces: `def add_catalysis(result: RheaResult, directions_text: str, catalysis_text: str, directions: RheaSnapshot, catalysis: RheaSnapshot, *, proteins: Identity, predicates: PredicateRegistry) -> None` (appends to `result.assertions`, `result.evidence`, `result.quarantine`, sets `result.coverage["catalysis"]`).

Rules: header checked exactly (`RHEA_ID DIRECTION MASTER_ID ID` and `RHEA_ID_MASTER RHEA_ID_LR RHEA_ID_RL RHEA_ID_BI`), else `ValueError`. A row's `MASTER_ID` must equal the master of `RHEA_ID` per the directions file, else quarantined `master_mismatch`. Rows for masters not among accepted events → filtered `reaction_not_imported`. Accessions resolved through `proteins` (secondary rewritten); not resolved → filtered `protein_not_in_store`. One assertion per distinct (primary accession, master): subject `uniprot:<acc>`, predicate = registry id of label `capable of`, object `rhea:<master>`, `context.taxon_id` = protein's taxon, qualifiers imported_curated, sign None, directness unknown. One evidence per assertion: source `Rhea-UniProt-SwissProt` record id `RHEA:<master>|<acc>`, raw pointer = first row line, annotation `DIRECTION` with the sorted distinct values as stated. Coverage `catalysis {input, collapsed, assertions, filtered_protein_not_in_store, filtered_reaction_not_imported, quarantined}` with input = collapsed + filtered_* + quarantined (rows that produced or merged into an assertion count as collapsed).

- [ ] **Step 1: Write failing tests**

```python
def test_rows_collapse_to_one_assertion_per_protein_and_master(): ...  # UN, LR, BI rows for one pair -> 1 assertion, DIRECTION annotation "BI,LR,UN"
def test_master_mismatch_quarantined(): ...
def test_protein_not_in_store_filtered(): ...
def test_reaction_not_imported_filtered(): ...   # row for a Preliminary master
def test_taxon_from_protein(): ...
def test_predicate_resolved_by_label(): ...      # equals PredicateRegistry lookup of "capable of", no literal RO id in the module
def test_catalysis_accounting_adds_up(): ...
def test_row_order_does_not_change_output(): ...
def test_bad_header_raises(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_rhea_catalysis.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(sources): Rhea catalysis as capable-of assertions`.

### Task 6: CLI, integration test, docs

**Files:**
- Modify: `src/lcbkg/sources/commands.py` (Rhea branch; `--chemistry` repeatable option; Rhea sibling configs `RHEA_FILES = ("rhea_directions.toml", "rhea2uniprot_sprot.toml")`), `README.md` (sources list).
- Create: `tests/integration/test_rhea_real.py`, `docs/sources/rhea.md`, `docs/adr/0012-rhea-chebi-reactions-and-chemistry.md` (Rhea parts; ChEBI and SIGNOR parts are added in S2-03b).
- Test: `tests/unit/sources/test_rhea_cli.py`.

**Interfaces:**
- Produces: `lcbkg source normalize --config configs/sources/rhea.toml --identity <uniprot dir>... --chemistry <chebi dir>... --output <dir>` writes `reactions.jsonl`, `entities.jsonl`, `ontology_relations.jsonl`, `assertions.jsonl`, `evidence.jsonl`, `manifests.jsonl` (three manifests), adapter quarantine and coverage; exits 1 if anything was quarantined, 2-style errors as other adapters. Missing `--chemistry` or `--identity` → `SnapshotError` message.

- [ ] **Step 1: Write failing tests**: CLI on fixture snapshots (fixture configs with `file://` URLs fetched via `--allow-file-url` into a tmp raw root, as existing CLI tests do) writes the expected files and prints a summary line; missing `--chemistry` exits non-zero with a message. Integration test (marked `integration`, skips if the pinned file is absent): `parse_rhea_rdf` on the pinned release gives 19,302 masters (18,612 Approved, 393 Preliminary, 297 Obsolete), 1,627 transport among non-obsolete, 7 unbalanced, 5,527 hierarchy links, no parse problems; `seed_chebi_ids` is non-empty and every id matches `^CHEBI:\d+$`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the CLI branch; write ADR 0012 (status proposed; decisions: Rhea as reaction source, master-only, L/R roles without direction, transport side field and schema 0.2.0, `rheacomp` prefix, has-part for reactive parts, polymer xref, catalysis via *capable of* and why not *enables*, catalysis dedup and accounting, preliminary/obsolete/hierarchy not imported, licence) and `docs/sources/rhea.md` (adapter contract per AGENTS.md §13, with the recon counts and limitations, including the 5-digit `rhea` pattern of Bioregistry 0.16.1).
- [ ] **Step 4: Run** the tests, then the full gate on the workstation: `sh temp/verify.sh` (mypy, ruff, contracts, unit + coverage, audit, secrets, prints, integration). Expected: all pass.
- [ ] **Step 5: Commit** `feat(sources): Rhea normalize CLI, ADR 0012 and source contract`.
