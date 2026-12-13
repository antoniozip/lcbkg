# S2-03b ChEBI subset and SIGNOR chemistry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Normalize the connected ChEBI 258 subset, make SIGNOR resolve its ChEBI references against it instead of creating chemical entities, and run the first real normalization of ChEBI, Rhea and SIGNOR.

**Architecture:**
- `sources/chebi_seeds.py` collects seed ids from the raw Rhea parse and the raw SIGNOR snapshots.
- `sources/chebi.py` parses `chebi.obo` with the existing OBO parser. It closes the seed set over conjugate acid/base chains and `is_a` ancestors, and emits entities, relations and `alt_id` mappings.
- SIGNOR takes the ChEBI dataset as a chemistry `Identity`, exactly as it takes UniProt.

**Tech Stack:** Python 3.11, pydantic v2, existing `sources/obo.py`, pytest; heavy runs on the workstation.

**Spec:** `plan/S2-03-rhea-chebi-design.md` (approved 2026-12-12), ADR 0012.

## Global Constraints

- ChEBI release 258 (2026-12-04), `https://ftp.ebi.ac.uk/pub/databases/chebi/ontology/chebi.obo.gz`, sha256 `f9f0ad30ec425673912776b11d409e88bd6160fab09862dff478680a3b9ec8ed`, 47762986 bytes, gzip. Header `data-version: 258`.
  - Licence: the LICENSE file is CC BY 4.0; the ontology README says "CC Attribution-ShareAlike 4.0". Record both and follow the LICENSE file.
  - Pinned from the current directory; `archive/rel258` does not exist yet (checked 2026-12-12).
- Never write ChEBI or RO ids from memory. Relation ids come from ChEBI's own `[Typedef]` stanzas, looked up by label (`is conjugate base of`, `is conjugate acid of`).
- No identity merge between protonation forms: conjugate relations are `OntologyRelation` existential restrictions, never mappings.
- Existing normalized datasets are never overwritten. New real outputs go to `data/normalized/chebi/258`, `data/normalized/rhea/143` and `data/normalized/signor/Oct2026-chebi258`. Stores and the derived bridge are rebuilt in S2-03c, not here.
- Branch `feature/s2-03b-chebi-signor` from master `2a34aa4`. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Rulings made while planning (deviations from the design, to ledger)

1. **Conjugate partners are followed transitively, not one hop.** In ChEBI 258, ATP(4−) `is conjugate base of` ATP(3−), and so on down to ATP. One hop would never connect SIGNOR's neutral ATP to Rhea's ATP(4−), so the closure follows the whole conjugate acid/base family of each seed, then adds `is_a` ancestors. Cost if wrong: a somewhat larger subset.
2. **Formula and charge are not imported in S2-03b.** The `Entity` contract has no fields for them, and adding fields means another contract change. They are counted in coverage (`property_values_not_imported`). Cost if wrong: they are added later with an ADR, when balance checking needs them (Phase 4).
3. **Only EXACT synonyms; no xrefs.** This is GO precedent. ChEBI xref prefixes (cas, kegg.compound, beilstein, …) are mostly not in the prefix registry. Cost if wrong: they can be added later from the same snapshot.
4. **SIGNOR keeps its existing secondary-id practice.** A rewritten ChEBI id is counted (`resolved_via_secondary`) as for UniProt. The cited id stays recoverable from the evidence's raw record pointer (the SIGNOR row). Cost if wrong: one annotation added later.
5. **`chemistry` is a required argument of `normalize_signor`.** It is required, not optional, so a run can never silently fall back to creating chemical entities.
6. **Seeds that do not resolve in ChEBI 258** (neither a primary id nor an `alt_id`) are listed in coverage. The reactions and claims that cite them are quarantined downstream (`unresolved_identifier`).

## Review Focus

1. A seed that is an `alt_id` resolves to its primary, which is emitted; the `alt_id` becomes a secondary-id mapping, so Rhea and SIGNOR resolution rewrites it.
2. An `alt_id` shared by two primaries, or equal to a primary id, is quarantined, never mapped (GO precedent).
3. A SIGNOR claim whose ChEBI id is not in the dataset is quarantined (`unresolved_identifier`). A complex with such a member is quarantined, together with the claims citing it. Other claims are unaffected.
4. The closure is deterministic and independent of stanza order and seed order.
5. No ChEBI `has role` or `has functional parent` relation, and no term outside the closure, leaks into the output.

---

### Task 1: ChEBI snapshot and seed collection

**Files:**
- Create: `configs/sources/chebi.toml`, `src/lcbkg/sources/chebi_seeds.py`.
- Test: `tests/unit/sources/test_chebi_seeds.py`.

**Interfaces:**
- Produces: `signor_chebi_ids(release_text: str, complexes_text: str, registry: PrefixRegistry) -> set[str]`. Claim sides with a chemical type and `DATABASE == "ChEBI"`, and complex members normalizing to `CHEBI:`, both via the same normalization SIGNOR uses. Also `rhea_chebi_ids(rdf_bytes: bytes) -> set[str]` (wraps `seed_chebi_ids(parse_rhea_rdf(...))`).

- [ ] **Step 1: Write failing tests**: on `tests/fixtures/signor/release_mini.tsv` and `complexes_mini.csv`, `signor_chebi_ids` returns `{"CHEBI:15377", "CHEBI:15379", "CHEBI:15422"}`; a PubChem chemical is not included; on the Rhea fixture, `rhea_chebi_ids` equals `seed_chebi_ids` of the parse.
- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_chebi_seeds.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement**; write the config (values above, citation verified via PubMed before pinning, limitations: subset only, formula/charge not imported, pinned from the current directory). Fetch on the workstation.
- [ ] **Step 4: Run** the tests. Expected: PASS. `uv run lcbkg source fetch --config configs/sources/chebi.toml` prints `ok:`.
- [ ] **Step 5: Commit** `feat(sources): pinned ChEBI 258 snapshot and chemistry seeds`.

### Task 2: ChEBI subset adapter

**Files:**
- Create: `src/lcbkg/sources/chebi.py`, `scripts/cut_chebi_fixture.py`, `tests/fixtures/chebi/chebi_mini.obo` (cut from 258 by the script: the closure of seeds {ATP CHEBI:15422, ATP(4−) CHEBI:30616, H2O CHEBI:15377, O2 CHEBI:15379} plus the typedefs), `tests/fixtures/chebi/README.md` (provenance; hand-added synthetic stanzas marked: an `alt_id` shared by two terms, an `alt_id` equal to a primary id, one obsolete term).
- Test: `tests/unit/sources/test_chebi.py`.

**Interfaces:**
- Consumes: `parse_text`/`parse_lines` from `sources/obo.py`.
- Produces:

```python
ADAPTER_VERSION = "chebi-obo/0.1.0"
CONJUGATE_LABELS = ("is conjugate base of", "is conjugate acid of")


@dataclass
class ChebiResult:
    entities: list[Entity]
    relations: list[OntologyRelation]  # subclass_of + conjugate restrictions, both ends in subset
    mappings: list[MappingRecord]  # alt_id -> primary, source_secondary_id
    quarantine: list[Quarantined]
    coverage: dict[str, Any]


def closure(stanzas: list[Stanza], seeds: set[str]) -> tuple[set[str], dict[str, list[str]]]:
    ...
    # -> (subset ids, {"unresolved": [...], "via_alt_id": [...]}); seeds resolved through alt_id;
    #    conjugate families followed transitively in both directions; then is_a ancestors


def normalize_chebi(
    lines: Iterable[str],
    config: SourceConfig,
    manifest: SourceManifest,
    seeds: set[str],
    registry: PrefixRegistry,
) -> ChebiResult: ...
```

Rules:
- Entity type `chemical_entity`, level class, `taxon_id` null, label = `name`, EXACT synonyms only, `obsolete`/`replaced_by` as stated.
- `is_a` → `subclass_of`. Conjugate relationships → existential restriction with the typedef's id and label. All other relationship types are counted, not imported.
- Header `data-version` must equal the config release, else `ValueError`.
- Coverage:
  - terms {input, in_subset, quarantined};
  - seeds {input, resolved_primary, resolved_alt_id, unresolved (sorted list)};
  - relations by type;
  - relationships_not_imported by type;
  - property_values_not_imported by tag;
  - synonyms by scope.

- [ ] **Step 1: Cut** the fixture on the workstation from `temp/chebi-recon/chebi.obo` and add the synthetic stanzas.
- [ ] **Step 2: Write failing tests**

```python
def test_closure_follows_conjugate_chain_and_ancestors(): ...  # ATP seed -> ATP(4-) in subset and vice versa; is_a parents present
def test_seed_via_alt_id_resolves_and_is_mapped(): ...  # alt id seed -> primary emitted; mapping alt -> primary
def test_unresolved_seed_listed(): ...
def test_conjugate_relation_ids_from_typedefs(): ...  # relation_id equals the fixture's [Typedef] id for the label
def test_has_role_and_functional_parent_not_imported(): ...  # counted only
def test_only_exact_synonyms(): ...
def test_shared_or_primary_alt_id_quarantined(): ...
def test_obsolete_term_flagged(): ...
def test_wrong_data_version_raises(): ...
def test_output_independent_of_stanza_and_seed_order(): ...
def test_output_validates(): ...  # validate_dataset: no quarantine
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/sources/test_chebi.py -q`. Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run.** Expected: PASS.
- [ ] **Step 6: Commit** `feat(sources): ChEBI connected-subset adapter`.

### Task 3: ChEBI CLI

**Files:**
- Modify: `src/lcbkg/sources/commands.py`.
- Test: `tests/unit/sources/test_chebi_cli.py`.

**Interfaces:**
- Produces: `lcbkg source normalize --config configs/sources/chebi.toml --output <dir>`. It reads the seed sources from the sibling configs `CHEBI_SEED_CONFIGS = ("rhea.toml", "signor.toml", "signor_complexes.toml")` (verified snapshots, offline) and writes `entities.jsonl`, `ontology_relations.jsonl`, `mappings.jsonl`, `manifests.jsonl` (ChEBI plus the seed snapshots' manifests), quarantine and coverage. A missing seed snapshot gives a `SnapshotError` message.

- [ ] **Step 1: Write failing tests**: CLI on the fixture configs (tmp raw root via `fetch(..., allow_file_url=True)`) writes the files and prints `terms: … subset: … seeds: … unresolved: …`; a missing seed snapshot exits non-zero with a message and writes nothing.
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(sources): ChEBI normalize CLI seeded from Rhea and SIGNOR`.

### Task 4: SIGNOR resolves ChEBI against the chemistry identity

**Files:**
- Modify: `src/lcbkg/sources/signor.py` (`normalize_signor(..., chemistry: Identity)`; `_Normalizer.side` for ChEBI; `_entities` no longer emits `CHEBI:` entities), `src/lcbkg/sources/signor_complexes.py` (`_Resolver.member` resolves ChEBI through `chemistry`; `build_complexes(..., chemistry)`), `src/lcbkg/sources/commands.py` (`--chemistry` for SIGNOR, required), `tests/unit/sources/test_signor.py` (fixtures get a synthetic chemistry identity), `tests/unit/sources/test_signor_families.py` if affected.

**Interfaces:**
- Consumes: `Identity` with `entity_types` (S2-03a).
- Produces: SIGNOR output with no `CHEBI:` entities; claims and complex members referencing ChEBI primaries; coverage `chemistry {primary, secondary, unresolved, ambiguous, obsolete}`.

- [ ] **Step 1: Write failing tests**
  - `test_signor_creates_no_chebi_entities`;
  - `test_signor_chebi_secondary_rewritten` (identity maps a fixture id as a secondary id);
  - `test_signor_unresolved_chebi_claim_quarantined` (`unresolved_identifier`);
  - `test_complex_with_unresolved_chebi_member_quarantined`;
  - `test_pubchem_and_rna_entities_still_created`;
  - `test_cli_signor_requires_chemistry`.

  Existing tests are updated to pass a chemistry identity holding the fixture's ChEBI ids, and their expectations stay unchanged apart from the absent `CHEBI:` entities.
- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_signor.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the SIGNOR tests and the full unit suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(sources): SIGNOR resolves ChEBI against the ChEBI dataset`.

### Task 5: Real runs, integration tests, docs

**Files:**
- Create: `tests/integration/test_chebi_real.py`, `docs/sources/chebi.md`.
- Modify: `docs/adr/0012-rhea-chebi-reactions-and-chemistry.md` (ChEBI and SIGNOR decisions, status), `docs/sources/signor.md` (chemicals now from ChEBI), `docs/sources/rhea.md` (real-run counts), `README.md`.

- [ ] **Step 1: Run on the workstation, nice'd and detached**, in order:
  1. `source normalize --config configs/sources/chebi.toml --output data/normalized/chebi/258`;
  2. `source normalize --config configs/sources/rhea.toml --chemistry data/normalized/chebi/258 --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 --output data/normalized/rhea/143`;
  3. `source normalize --config configs/sources/signor.toml --chemistry data/normalized/chebi/258 --identity … --output data/normalized/signor/Oct2026-chebi258`.

  Record the counts and timings. Each output validates when loaded together with its identity datasets.
- [ ] **Step 2: Write the integration test** (marked `integration`, skips without the pinned files and outputs). It asserts the measured ChEBI counts (seeds, subset, unresolved list) and Rhea counts (accepted, quarantined by reason, catalysis assertions). It checks that SIGNOR has no `CHEBI:` entity and that its claim count differs from `Oct2026` only by the ChEBI-unresolved quarantine, which is reported. It also asserts that ATP (CHEBI:15422) and ATP(4−) (CHEBI:30616) are linked by a chain of conjugate relations in the subset.
- [ ] **Step 3: Write the docs** with the real numbers.
- [ ] **Step 4: Run** `sh temp/verify.sh` on the workstation. Expected: everything passes.
- [ ] **Step 5: Commit** `feat(sources): first real ChEBI/Rhea/SIGNOR normalization, ADR 0012 and source docs`.
