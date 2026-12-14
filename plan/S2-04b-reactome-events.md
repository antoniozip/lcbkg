# S2-04b Reactome events, membership and real runs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn curated Reactome events into reaction events with participants, compartments, catalysts and regulators; add complex, set and pathway membership; write one dataset per species plus a shared one; re-seed ChEBI; run all 15 species.

**Architecture:**
- `sources/reactome_events.py` consumes a `BioPaxDoc` and the S2-04a `ReactomeEntities`. It emits `ReactionEvent`, membership `Assertion` and `Evidence` records.
- The `lcbkg source normalize` branch for Reactome loops over the species files, merges the shared `R-ALL` entities across files, and writes `<output>/<species>/` plus `<output>/shared/`.
- ChEBI seeding gains Reactome's raw ChEBI ids.

**Tech Stack:** Python 3.11, pydantic contracts, pytest.

**Spec:** `plan/S2-04-reactome-design.md` (approved; builder-check resolutions; resolution 5 amended).

## Global Constraints

- **Curated events only.**
  - A reaction with any participant or controller that S2-04a quarantined is quarantined: `participant_unavailable`, naming the entity and its code.
  - A ChEBI participant that does not resolve in the ChEBI dataset gives `unresolved_identifier`.
- **Direction:** `conversionDirection` LEFT-TO-RIGHT → `left_to_right`; any other value → `unknown` (counted).
- **Context:** `taxon_id` = the species file's organism (the curated species of the event). Compartment = the participant's GO `cellularLocation`.
- **Stoichiometry:** from `participantStoichiometry` (integer coefficient) when stated, otherwise null (not stated is not 1). `balance_status` is unknown (Reactome states no balance).
- **Roles:** left → reactant, right → product; `Catalysis` → catalyst; `Control` ACTIVATION → activator, INHIBITION → inhibitor. Duplicates of the same (entity, role, compartment, side) are merged.
- **Event type:** transport when the same reference entity (same UniProt or ChEBI reference) occurs on both sides in different compartments; otherwise biochemical reaction. `Degradation` → biochemical reaction with reactants only, annotated `bioPAX_class=Degradation`.
- **Evidence:** one per event, pathway, complex and set. Source record id = stable id. PubMed publications. Annotation `reviewed_dates` holds only the ISO dates found in credit comments; names are never stored.
- **Predicates by label.** The spec widens three relations (ADR 0013): `has member` (domain + protein complex, gene, RNA, chemical entity; range + proteoform, protein complex, protein family, gene, RNA, chemical entity), `has component` (range + gene), `part of` (domain + reaction, transport event).
- **Shared R-ALL entities:** the union over all species files by id. The source ref of the alphabetically first file wins (deterministic).
- **ChEBI re-seed output:** `data/normalized/chebi/258-reactome` (the existing directory is never overwritten). Rhea and SIGNOR outputs are re-checked, not regenerated, because ChEBI grows as a superset.
- Branch `feature/s2-04b-reactome-events` from master `ff7f137`.

## Rulings made while planning

1. **A missing stoichiometry is null, not 1.** The contract reads null as unknown. Reactome states coefficients explicitly in 4,406 places.
2. **A reaction with an unavailable participant is quarantined whole,** never emitted partially (AGENTS: no silent drops). Cost: about 3,325 human reactions, already measured in S2-04a.
3. **A Control or Catalysis whose controlled event is not a curated reaction or degradation is counted, not imported.** In release 98 every control targets a reaction or degradation.
4. **`TemplateReaction` pathway components are counted and their `part of` links dropped** (TemplateReaction is not imported).

## Review Focus

1. A reaction with a quarantined complex is quarantined with a message naming it; other reactions in the same pathway are unaffected.
2. A curated pathway whose component is a set-aside (inferred) event drops only that `part of` link, counted.
3. A ChEBI participant cited by a secondary id resolves to the primary (counted); an unknown id quarantines the reaction.
4. Shared `R-ALL` entities appear once across species datasets.
5. Repeated runs give byte-identical datasets.

---

### Task 1: Predicate ranges

**Files:** `ontologies/predicates/lcbkg_predicates.spec.toml`, regenerated registry; test `tests/unit/sources/test_rhea_registry.py`, or a new `test_reactome_registry.py`.

- [ ] **Step 1:** Write failing tests asserting the widened domain and range types, looked up by label.
- [ ] **Step 2:** RED. Edit the spec with scope notes citing ADR 0013. Run `predicates resolve`. GREEN, and `--check` passes.
- [ ] **Step 3: Commit** `feat(ontologies): widen has member, has component and part of for Reactome (ADR 0013)`.

### Task 2: Reaction events

**Files:** create `src/lcbkg/sources/reactome_events.py`, `tests/unit/sources/test_reactome_events.py`.

**Interfaces:**

```python
@dataclass
class ReactomeEvents:
    events: list[ReactionEvent]
    assertions: list[Assertion]  # membership (Task 3)
    evidence: list[Evidence]
    quarantine: list[Quarantined]
    coverage: dict[str, Any]


def normalize_events(
    doc: BioPaxDoc,
    file_name: str,
    entities: ReactomeEntities,
    snapshot: ReactomeSnapshot,
    *,
    chemistry: Identity,
    predicates: PredicateRegistry,
) -> ReactomeEvents: ...
```

Entity ids are taken from the S2-04a result: built entities keyed by rdf:ID (add `ReactomeEntities.by_rid: dict[str, str]` → entity or ChEBI id, and `problems: dict[str, str]` → reason code).

- [ ] **Step 1: Failing tests** on the human fixture:
  - R-HSA-200421: catalyst and activator participants; direction left_to_right; taxon 9606; compartments are GO ids; publications.
  - R-HSA-1592244: proteoform participants; ATP/ADP as ChEBI ids with compartment; stoichiometry from the stated coefficients or null.
  - The host–pathogen reaction is quarantined `participant_unavailable`, naming R-HSA-9999077.
  - Transport classification, using a synthetic element pair.
  - A ChEBI secondary id is rewritten, and an unknown one quarantines the reaction.
  - Degradation annotation; reviewed dates carry no names.
  - Accounting: curated = emitted + quarantined.
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(sources): Reactome reaction events with catalysis and regulation`.

### Task 3: Membership

**Files:** extend `reactome_events.py` and its tests.

Rules:
- complex → `has component` → component (stoichiometry annotation);
- set → `has member` → member;
- component event or sub-pathway → `part of` → pathway.

Each assertion is imported_curated with evidence on the source element and no context taxon (class-level structure stated by Reactome). Links to quarantined or set-aside nodes are dropped and counted.

- [ ] **Step 1: Failing tests:**
  - AMPK complex components (fixture);
  - the chemical set members are ChEBI ids;
  - R-HSA-200421 is part of R-HSA-380972;
  - mouse: a link to an inferred event is dropped and counted;
  - every assertion validates against the predicate domain/range types.
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(sources): Reactome complex, set and pathway membership`.

### Task 4: CLI, shared entities, ChEBI seeds

**Files:** modify `src/lcbkg/sources/commands.py` (Reactome branch; `CHEBI_SEED_CONFIGS` gains `reactome.toml`); create `tests/unit/sources/test_reactome_cli.py`.

- [ ] **Step 1: Failing tests:**
  - the CLI on a two-member fixture zip writes `homo_sapiens/`, `mus_musculus/` and `shared/` datasets, each with the manifest;
  - a shared entity used by both files appears once;
  - `--chemistry` and `--identity` are required;
  - the ChEBI CLI with a Reactome config next to it counts Reactome seeds.
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(sources): Reactome normalize CLI, shared entities and ChEBI seeding`.

### Task 5: Real runs, integration, docs

- [ ] **Step 1 (detached):**
  - ChEBI → `data/normalized/chebi/258-reactome`;
  - re-check Rhea 143 and SIGNOR against it: every cited id still resolves;
  - Reactome → `data/normalized/reactome/98`;
  - validate each species dataset together with UniProt, ChEBI and shared.

  Record counts and times.
- [ ] **Step 2:** Integration test pinning human/mouse/rat event counts, quarantine by reason, membership counts and the shared entity count.
- [ ] **Step 3:** ADR 0013 (event decisions, results) and `docs/sources/reactome.md`. Run `verify.sh`.
- [ ] **Step 4: Commit** `feat(sources): Reactome real normalization, ADR 0013 and source docs`.
