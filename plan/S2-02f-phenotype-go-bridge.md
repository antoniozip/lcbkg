# S2-02f Phenotype → GO Process Bridge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let strict-context queries (with `--include-inferred`) reach GO biological processes, through inferred bridge claims derived from SIGNOR phenotype claims and an agent-drafted, unreviewed phenotype → GO mapping table.

**Architecture:**
- One RO predicate, *acts upstream of or within* (RO:0002264, unsigned, direction carried by the sign), is added to the spec. This follows the ADR 0011 amendment: RO:0004032/4033 have no text definition.
- A new package `lcbkg.derive` holds a mapping-table loader, checked against the pinned GO dataset, and a deterministic derivation. The derivation reads the normalized SIGNOR and GO datasets and writes a separate derived dataset of inferred assertions and mapping records.
- A new CLI command, `lcbkg derive signor-phenotype-go`, runs it.
- The table is drafted on the workstation against the pinned data. The energy-stress store gains the derived dataset as a fifth input.

**Tech Stack:** Python 3.11+, pydantic contracts, pytest, ruff, mypy, uv. Real-data steps run on the workstation (nice'd, detached).

**Spec:** `docs/adr/0011-signor-phenotype-go-process-bridge.md` (approved 2026-12-11).

## Global Constraints

> **Execution amendment (Task 1, 2026-12-11).** RO:0004032/RO:0004033 have no text definition in the pinned RO. Wherever this plan names *acts upstream of or within, positive/negative effect*, read **one** predicate, *acts upstream of or within* (RO:0002264): causal, `causal_sign` unset, with the derived assertion's `qualifiers.sign` = the premise's sign. The registry becomes 38 predicates, 20 causal. See ADR 0011, the amendment to decision 3.

- **Bridge predicates.** Resolved by label from RO 2026-09-04; never write ids by hand.
  - `acts upstream of or within, positive effect` (expected RO:0004032): `family = "causal"`, `causal_sign = 1`;
  - `acts upstream of or within, negative effect` (expected RO:0004033): `family = "causal"`, `causal_sign = -1`.
  - Both have:
    - `domain_types = ["protein", "protein_isoform", "proteoform", "protein_complex", "protein_family", "chemical_entity", "rna"]`;
    - `range_types = ["biological_process"]`;
    - `allowed_object_variables = ["process_rate"]`;
    - no `implied_directness`.
  - The registry becomes 39 predicates, 21 of them causal.
- **Rule id:** `lcbkg:rule-signor-phenotype-go-exact`.
- **Mapping table** `ontologies/mappings/signor_phenotype_go.tsv`:
  - UTF-8, tab-separated, header exactly `signor_id	signor_name	relation	go_id	go_label	evidence	note`;
  - `relation` ∈ {`exact`, `close`, `broad`, `narrow`, `none`};
  - `evidence` is `;`-separated from {`name_label`, `name_exact_synonym`, `definition`, `agent_judgement`}.
- **Loader rules.** Each failure raises `PhenotypeMapError`:
  - header mismatch;
  - repeated `signor_id`;
  - `signor_id` not a phenotype entity of the SIGNOR dataset;
  - `none` row with a `go_id`, or a non-`none` row without one;
  - `go_id` missing from the GO dataset, obsolete, not `biological_process`, or `go_label` ≠ the GO entity label (exact string);
  - an `exact` row without `agent_judgement` in its evidence, or with an empty `note`;
  - a second `exact` row for the same `go_id`;
  - unknown relation or evidence token.
- **Mapping records:**
  - `method = manual_curation`;
  - `mapping_version` = SHA-256 hex of the table bytes;
  - `justification` = `"agent-proposed, unreviewed; evidence: <evidence>; <note>"`.
  - `none` rows become `relation = unresolved` with no candidates. **Plan ruling:** `MappingRelation` has no `none`, and `unresolved` with empty candidates is the existing way to say "no faithful target".
- **Derivation.** It applies only when all of these hold:
  - the premise's object is a phenotype with an `exact` row;
  - `qualifiers.sign` ∈ {1, −1};
  - `qualifiers.negated` is false;
  - `epistemic_status` ∈ {`imported_curated`, `observed`};
  - the premise's subject entity type is in the bridge predicates' domain.

  Each derived assertion has:
  - `object_variable = "process_rate"`;
  - `directness = "unknown"`;
  - `epistemic_status = "inferred"`;
  - `inference = {rule_id, premise_ids: (premise.assertion_id,)}`;
  - the premise's context and `evidence_ids`;
  - a minted id.
- The derived dataset writes `assertions.jsonl`, `mappings.jsonl` and `coverage.json`, and **no** source manifest.
- **Coverage keys:** `inputs` (SIGNOR and GO snapshot ids), `mapping_table_sha256`, `rule_id`, `rows_by_relation`, `derived`, `skipped` (by reason).
- **Labels.** Every row is agent-drafted and unreviewed (user decision). Bridge claims enter strict answers only with `--include-inferred`.
- **Workflow:**
  - branch `feature/s2-02f-phenotype-go-bridge`; Conventional Commits, ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - merge `--no-ff` only on the user's go-ahead. The repo is public at `antoniozip/lcbkg`: push only when the user asks.

## Review Focus

1. **A table row naming a SIGNOR phenotype id missing from the SIGNOR dataset** (typo or stale id) → `PhenotypeMapError`, never a dangling mapping record that fails the build later. Test in Task 2.
2. **GO label differing only in case or whitespace** from the pinned label → fails (exact compare), so a drifted GO release is caught. Test in Task 2.
3. **A negated SIGNOR claim, or an already-inferred premise, into an exact-mapped phenotype** → no derived claim, counted under `skipped`. Test in Task 3.
4. **A premise whose subject is itself a phenotype or a GO process** (outside the bridge domain) → skipped (`subject_outside_domain`), not a domain violation at build time. Test in Task 3.
5. **Rerunning the derivation on identical inputs** → byte-identical files, so build gate G2 holds. Test in Task 3.

---

### Task 1: Bridge predicates

**Files:**
- Modify `ontologies/predicates/lcbkg_predicates.spec.toml`: two `[[predicate]]` blocks after `causally influences`, with the values in Global Constraints, plus:
  - `scope_note = "Material entity to process: the entity affects the process's rate in the stated direction; does not claim it acts upstream of rather than within the process. Used for inferred SIGNOR phenotype bridges (ADR 0011)."`;
  - `counterexamples = ["Participation without a stated direction of effect does not qualify."]`.
- Regenerate with `uv run lcbkg predicates resolve`: `lcbkg_predicates.jsonl`, `manifest.jsonl`.
- Modify `tests/unit/test_family_predicates.py`: the family **domain** set now also includes the two new labels, the range set is unchanged. Replace the two `==` checks with explicit `FAMILY_DOMAIN` and `FAMILY_RANGE` sets.
- Modify `tests/integration/test_ro_predicates_real.py`: 37 → 39, causal 19 → 21.
- Modify `README.md`: predicate count 37 → 39.
- Add `docs/adr/0011-signor-phenotype-go-process-bridge.md` (the approved draft; set Status to Accepted) and this plan to the commit.
- Test: new `tests/unit/test_bridge_predicates.py`.

**Interfaces:**
- Produces registry labels `"acts upstream of or within, positive effect"` and `"acts upstream of or within, negative effect"`.

- [ ] **Step 1: Branch** `git checkout -b feature/s2-02f-phenotype-go-bridge` from master `ae489c3`.
- [ ] **Step 2: Failing test**

```python
BRIDGE = {
    "acts upstream of or within, positive effect": 1,
    "acts upstream of or within, negative effect": -1,
}


def test_bridge_predicates_resolved_from_ro(registry):
    by_label = {d.label: d for d in registry}
    for label, sign in BRIDGE.items():
        d = by_label[label]
        assert d.family is PredicateFamily.CAUSAL and d.causal_sign == sign
        assert set(d.range_types) == {EntityType.BIOLOGICAL_PROCESS}
        assert (
            EntityType.PHENOTYPE not in d.domain_types
            and EntityType.BIOLOGICAL_PROCESS not in d.domain_types
        )
        assert set(d.allowed_object_variables) == {VariableKind.PROCESS_RATE}
        assert d.implied_directness is None
    assert by_label["acts upstream of or within, positive effect"].predicate_id == "RO:0004032"
    assert by_label["acts upstream of or within, negative effect"].predicate_id == "RO:0004033"
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/test_bridge_predicates.py -q`. Expected: FAIL (KeyError).
- [ ] **Step 4: Implement** the spec edit and regenerate. If `predicates resolve` rejects a label, stop and re-read the pinned RO term; never change the label to make it resolve.
- [ ] **Step 5: Verify** `predicates resolve --check` and `schema export --check` pass, and the full unit suite is green.
- [ ] **Step 6: Commit** `feat(ontology): add RO acts-upstream-of-or-within effect predicates for process bridges (ADR 0011)`.

### Task 2: Mapping-table loader

**Files:**
- Create `src/lcbkg/derive/__init__.py`, with `__all__`.
- Create `src/lcbkg/derive/phenotype_map.py`, with:
  - `class PhenotypeMapError(ValueError)`;
  - `@dataclass(frozen=True) class MapRow`, fields:
    - `signor_id: str`;
    - `signor_name: str`;
    - `relation: str`;
    - `go_id: str | None`;
    - `go_label: str | None`;
    - `evidence: tuple[str, ...]`;
    - `note: str`;
    - `line_no: int`;
  - `@dataclass(frozen=True) class PhenotypeMap`: `rows: tuple[MapRow, ...]`, `sha256: str`, method `exact_targets() -> dict[str, str]` (SIGNOR phenotype CURIE `signor:<id>` → GO id);
  - `def load_phenotype_map(path: Path, signor: Dataset, go: Dataset) -> PhenotypeMap`.
- Create `tests/fixtures/phenotype_go/` (synthetic; README says so):
  - `map_ok.tsv`;
  - one small TSV per failure case, or build them in `tmp_path` inside the tests;
  - `go_mini.jsonl` / `signor_mini/`, or build `Dataset` objects in code, as `tests/unit/query/test_query.py` does.
- Test: `tests/unit/derive/test_phenotype_map.py`.

**Interfaces:**
- Consumes: `Dataset` (`lcbkg.validate.dataset`), `Entity`, `EntityType`.
- Produces: `load_phenotype_map`, `PhenotypeMap.exact_targets()`, `PhenotypeMap.sha256`, `PhenotypeMapError`.

- [ ] **Step 1: Failing tests.** One test per loader rule in Global Constraints, each asserting `pytest.raises(PhenotypeMapError, match=<rule keyword>)`, plus:

```python
def test_valid_table_loads_and_exposes_exact_targets(): ...
    assert pm.exact_targets() == {"signor:SIGNOR-PH1": "GO:0000001"}
    assert pm.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
def test_label_differing_in_case_fails(): ...                  # Review Focus 2
def test_unknown_signor_phenotype_fails(): ...                 # Review Focus 1
def test_second_exact_to_same_go_term_fails(): ...
def test_exact_without_agent_judgement_or_note_fails(): ...
def test_none_row_with_go_id_fails(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/derive -q`. Expected: FAIL (import error).
- [ ] **Step 3: Implement** with `csv.reader(..., delimiter="\t")`. Strip only the newline, never inner whitespace. Each message names the line number.
- [ ] **Step 4: Run** the tests, `mypy` and `ruff`. Expected: green.
- [ ] **Step 5: Commit** `feat(derive): load and check the SIGNOR phenotype to GO mapping table`.

### Task 3: Derivation and CLI

**Files:**
- Create `src/lcbkg/derive/phenotype_bridge.py`, with:
  - `RULE_ID = "lcbkg:rule-signor-phenotype-go-exact"`;
  - `@dataclass class BridgeResult`: `assertions: list[Assertion]`, `mappings: list[MappingRecord]`, `coverage: dict[str, Any]`;
  - `def derive_phenotype_bridge(signor: Dataset, go: Dataset, table: PhenotypeMap, predicates: PredicateRegistry) -> BridgeResult`.
- Create `src/lcbkg/derive/commands.py`: `add_derive_parser(sub)`, which registers `derive signor-phenotype-go` with `--signor`, `--go`, `--mapping` (default `ontologies/mappings/signor_phenotype_go.tsv`), `--predicates` (default registry), `--output`; and `run_derive(args) -> int`. Write the output with `write_dataset(out, {"assertion": ..., "mapping": ...}, [], coverage)`.
- Modify `src/lcbkg/cli.py`: register the parser and dispatch `args.command == "derive"`.
- Test: `tests/unit/derive/test_phenotype_bridge.py`. Build the SIGNOR and GO `Dataset` fixtures in code:
  - entities: protein P (human), complex C, phenotype PH1 (exact), PH2 (close), PH3 (none), GO process G1;
  - SIGNOR assertions:
    - P → PH1, sign +1, human;
    - C → PH1, sign −1;
    - P → PH2, sign +1;
    - P → PH1 negated;
    - P → PH1 with sign None;
    - PH3 → P (phenotype as subject: not a premise, so not counted);
    - G1 → PH1 (a GO process as subject: skipped `subject_outside_domain`).

**Interfaces:**
- Consumes: Task 1 labels (looked up in the registry by label) and Task 2 `PhenotypeMap`.
- Produces: the derived dataset files; CLI `lcbkg derive signor-phenotype-go`.

- [ ] **Step 1: Failing tests**

```python
def test_exact_signed_premises_become_inferred_process_claims(result, registry):
    pos, neg = sorted(result.assertions, key=lambda a: a.qualifiers.sign)[::-1]
    assert label(pos.predicate_id) == "acts upstream of or within, positive effect"
    assert (pos.subject_id, pos.object_id) == (P, G1)
    assert pos.qualifiers.object_variable is VariableKind.PROCESS_RATE
    assert pos.qualifiers.directness is Directness.UNKNOWN
    assert pos.qualifiers.epistemic_status is EpistemicStatus.INFERRED
    assert pos.inference.rule_id == RULE_ID and pos.inference.premise_ids == (PREMISE_P_PH1,)
    assert pos.context == premise.context and pos.evidence_ids == premise.evidence_ids
    assert label(neg.predicate_id) == "acts upstream of or within, negative effect"
def test_non_exact_unsigned_negated_and_out_of_domain_are_skipped(result):  # Review Focus 3, 4
    assert len(result.assertions) == 2
    assert result.coverage["skipped"] == {"not_exact": 1, "unsigned": 1, "negated": 1, "subject_outside_domain": 1}
def test_mapping_records_are_labelled_unreviewed(result):
    assert all(m.justification.startswith("agent-proposed, unreviewed") for m in result.mappings)
    assert {m.relation for m in result.mappings} == {MappingRelation.EXACT, MappingRelation.CLOSE, MappingRelation.UNRESOLVED}
def test_derivation_is_deterministic(tmp_path):  # Review Focus 5
    # run the CLI twice into two dirs; every file is byte-identical
def test_derived_dataset_validates_with_inputs(tmp_path):
    # SIGNOR + GO + derived dataset pass validate_dataset with no new quarantine
def test_strict_default_excludes_bridge_and_include_inferred_admits_it_flagged(...):
    # project_causal default: bridge excluded ("inferred" reason); include_inferred: present, flags contain "inferred"
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/derive -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Iterate premises sorted by `assertion_id`.
  - Mapping ids are minted with `with_minted_id`.
  - Mapping records cover every table row, including rows whose phenotype has no premises.
  - The skip reasons are exactly the four in the test, plus `not_curated` for other epistemic statuses.
- [ ] **Step 4: Run** the unit suite, `mypy` and `ruff`. Expected: green.
- [ ] **Step 5: Commit** `feat(derive): derive inferred SIGNOR phenotype to GO process bridge claims (ADR 0011)`.

### Task 4: Draft the mapping table on real data

**Files:**
- Create `scripts/draft_phenotype_candidates.py`: reads the pinned SIGNOR phenotype list and GO entities and definitions (from `data/raw/go/2026-08-05/go.obo`). It writes, to stdout or `temp/`, per phenotype: the name and description, plus GO candidates by label, EXACT synonym, word-for-word definition, and keyword search over live process labels. It is a helper; nothing it outputs is used without a per-row judgement.
- Create `ontologies/mappings/signor_phenotype_go.tsv`: 227 rows, one per distinct phenotype.
- Create `ontologies/mappings/signor_phenotype_go.md`: how the table was drafted, the evidence vocabulary, the rules for `exact`, "agent-proposed, unreviewed", and the counts per relation.
- Test: `tests/integration/test_phenotype_map_real.py`. The table loads against the normalized SIGNOR Oct2026 and GO 2026-08-05 datasets, has 227 rows, and pins the counts per relation once drafted.

**Interfaces:**
- Consumes: Task 2 loader.
- Produces: the real table.

- [ ] **Step 1: Write the integration test**, asserting the table loads and covers exactly the 227 SIGNOR phenotype ids. Run it: FAIL (no table).
- [ ] **Step 2: Run the candidate helper** on the workstation.
- [ ] **Step 3: Draft every row.** For each phenotype, compare SIGNOR's description with the candidate GO term's definition.
  - Use `exact` only when they describe the same process, and record why in `note`.
  - Use `close`/`broad`/`narrow` when the scopes differ.
  - Use `none` for outcomes or states with no faithful process (e.g. "Cell_cycle_block"), or no description, stating why.
  - Every `go_id` and `go_label` is copied from the helper output (the pinned GO), never typed from memory.
  - Draft in batches of about 40 and load-check after each batch.
- [ ] **Step 4: Run the integration test.** Expected: PASS. Pin the counts per relation in the test and the README.
- [ ] **Step 5: Commit** `feat(ontology): agent-drafted SIGNOR phenotype to GO process mapping table (unreviewed)`.

### Task 5: Real data, store and question

**Files:**
- Modify `configs/energy_stress.toml`: add `"data/derived/signor-phenotype-go/<table sha12>"` as the fifth input. **Plan ruling:** derived datasets live under `data/derived/`, git-ignored like `data/normalized/`; add it to `.gitignore` with a `.gitkeep`.
- Modify `tests/integration/test_cq_energy_stress.py`:
  - new `CONTENT_HASH`;
  - strict default expectations unchanged (they must still pass, not be edited);
  - a new test: strict human with `include_inferred=True` gives AMPK → mTORC1 → GO:0006914, flagged `inferred`, with the bridge edge's premise = the SIGNOR mTORC1 → Autophagy assertion, plus its evidence;
  - pin the path set after a hand check.
- Create `docs/reports/s2-02f-phenotype-bridge.md`: inputs, counts, the default-unchanged check, the inferred answers and their premises and evidence, and the limitations.
- Modify `README.md` (derive command), `docs/sources/signor.md` (pointer), `plan/S2-02-scoping.md` (S2-02f done).

- [ ] **Step 1: Derive on the workstation:** `lcbkg derive signor-phenotype-go --signor data/normalized/signor/Oct2026 --go data/normalized/go/2026-08-05 --output data/derived/signor-phenotype-go/<sha12>`. Record the coverage.
- [ ] **Step 2: Rebuild the store twice.** Expected: same content hash, `cmp` SAME on every record file, only `secondary_id_shared` quarantined.
- [ ] **Step 3: Run the existing CQ tests unchanged.** Expected: PASS. This proves the strict default answers did not move.
- [ ] **Step 4: Query with `--include-inferred`** (strict and permissive) and hand-check each new edge's premise against its SIGNOR release row. Write the report.
- [ ] **Step 5: Update expectations, then run** the integration suite, the unit suite with coverage, and `/verify` checks. Expected: all pass.
- [ ] **Step 6: Commit** `test(derive): energy-stress store with the phenotype bridge (S2-02f)`. Report to the user; merge only on their go-ahead.
