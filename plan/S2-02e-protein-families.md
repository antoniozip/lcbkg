# S2-02e Protein Families Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import SIGNOR protein families as `protein_family` entities with non-causal membership, recover family-level SIGNOR claims, and keep families at path ends in strict causal answers.

**Architecture:**
- A new vocabulary value and predicate-spec changes come first, with the generated contract and predicate files regenerated.
- A new module `signor_families.py` resolves family members and taxa, mirroring `signor_complexes.py`. Complexes then accept accepted families as members, and the SIGNOR adapter loads the families snapshot.
- Path search receives node types from the projection. In strict mode it refuses to pass through a family; in permissive mode it flags such paths and leaves them unsigned.

**Tech Stack:** Python 3.11+, pydantic contracts, pytest, ruff, mypy, uv. Real-data steps run on the workstation (nice'd, detached).

**Spec:** `docs/adr/0010-protein-family-entities.md` (approved 2026-12-11).

## Global Constraints

- New entity type value: `protein_family`. It is species-qualified (`taxon_id` required).
- Membership predicate: *has member*, resolved by label from the pinned RO 2026-09-04, which gives `RO:0002351`. Never write the ID by hand into the spec.
  - family `taxonomy_structure`;
  - domain `["protein_family"]`;
  - range `["protein", "protein_isoform"]`.
- `protein_family` is added to the domain **and** range of exactly 13 predicates:
  - the 12 causal ones: the eight *directly/indirectly positively/negatively regulates activity/quantity of*, plus *directly regulates activity of*, *regulates activity of*, *regulates quantity of* and *causally influences*;
  - *molecularly interacts with*.
- `protein_family` is also added to the **range** of *has component*, and nowhere else.
- The family taxon is the single taxon of all members. Any unresolved or ambiguous member, or more than one taxon, rejects the family with `family_taxon_undetermined`, together with every row using it.
- The 475 rows marked "inferred from family member" stay quarantined (`source_inferred_without_premises`).
- Strict mode (`ContextMode.STRICT`): a path never passes through a family node.
- Permissive mode: such paths are kept, flagged `family_intermediate`, and get `composed_sign = None`.
- Caveat strings, copied exactly:
  - `FAMILY_NODE_CAVEAT = "family node: claim about an unspecified member; not a claim about each member"`;
  - `FAMILY_INTERMEDIATE_CAVEAT = "passes through a protein family: the steps may concern different members; composed sign unresolved"`.
- The schema stays at 0.1.0 (additive change).
- `ADAPTER_VERSION` becomes `"signor-tsv/0.2.0"`.
- Real data: 88 families accepted and 4 rejected, exactly. (Executed: 89/3 measured; the 88/4 estimate ignored secondary accessions; ADR 0010 updated.)
- Workflow:
  - branch `feature/s2-02e-protein-families`, Conventional Commits, each message ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - merge `--no-ff` only after the user says go ahead; no push.

## Review Focus

1. **Release row naming a family absent from the families list** → `dangling_signor_entity`, not a crash. Test in Task 3.
2. **Family listed twice with different member lists** → `read_entity_list` reports a conflict. The family is treated as quarantined (`signor_entity_quarantined`) and is never half-built. Test in Task 3.
3. **Family member given as a secondary accession, or as an isoform id** → resolves through `Identity`. An ambiguous secondary blocks the family. Tests in Task 2.
4. **One-edge strict query whose source or target is a family** → returned with `FAMILY_NODE_CAVEAT`, not pruned. Pruning applies only to *intermediate* nodes. Test in Task 4.
5. **Family row whose `DATABASE` is not `SIGNOR`** → `unsupported_identifier_database`. Test in Task 3.

---

### Task 1: Vocabulary, predicate spec and generated files

**Files:**
- Modify:
  - `src/lcbkg/contracts/vocab.py`: add `PROTEIN_FAMILY = "protein_family"` after `PROTEIN_COMPLEX`, and add it to `SPECIES_QUALIFIED_TYPES`;
  - `ontologies/predicates/lcbkg_predicates.spec.toml`: the 13 domain/range additions and the *has component* range;
  - new `[[predicate]]` block after *has component*:
    - `relation_label = "has member"`, `family = "taxonomy_structure"`;
    - `domain_types = ["protein_family"]`, `range_types = ["protein", "protein_isoform"]`;
    - `scope_note = "Protein family membership as listed by the source; a family is a group of alternatives, not a complex."`;
    - `counterexamples = ["Complex subunits use 'has component'."]`.
- Regenerate (`uv run lcbkg schema export`, then `uv run lcbkg predicates resolve`):
  - `schemas/0.1.0/*.json`;
  - `ontologies/shapes/lcbkg-0.1.0.shapes.ttl`;
  - `docs/semantics/data-dictionary.md`;
  - `ontologies/predicates/lcbkg_predicates.jsonl`;
  - `ontologies/predicates/manifest.jsonl`.
- Modify `docs/adr/0010-protein-family-entities.md`: Status → `Accepted`.
- Test:
  - `tests/unit/contracts/test_entity.py`, or the existing entity test file: locate it with `grep -rl "taxon_required" tests/unit`;
  - new `tests/unit/test_family_predicates.py`;
  - `tests/integration/test_ro_predicates_real.py:72`: change 36 → 37; the causal count stays 19.

**Interfaces:**
- Produces:
  - `EntityType.PROTEIN_FAMILY`;
  - the predicate label `"has member"`, present in `PredicateRegistry`, with `protein_family` in its domain.

- [ ] **Step 1: Create the branch** — `git checkout -b feature/s2-02e-protein-families`. Expected: it is created from `master` at `a75443b`.
- [ ] **Step 2: Write failing tests**

```python
def test_protein_family_requires_taxon():  # in the entity test file
    with pytest.raises(ValidationError, match="taxon_required"):
        Entity(..., entity_type=EntityType.PROTEIN_FAMILY, taxon_id=None, ...)

FAMILY_PREDICATES = {  # tests/unit/test_family_predicates.py, against the generated registry
    "directly positively regulates activity of", "directly positively regulates quantity of",
    "directly negatively regulates activity of", "directly negatively regulates quantity of",
    "indirectly positively regulates activity of", "indirectly positively regulates quantity of",
    "indirectly negatively regulates activity of", "indirectly negatively regulates quantity of",
    "directly regulates activity of", "regulates activity of", "regulates quantity of",
    "causally influences", "molecularly interacts with",
}
def test_family_allowed_exactly_where_adr_says():
    for d in registry:
        assert (EntityType.PROTEIN_FAMILY in d.domain_types) == (d.label in FAMILY_PREDICATES | {"has member"})
        assert (EntityType.PROTEIN_FAMILY in d.range_types) == (d.label in FAMILY_PREDICATES | {"has component"})
def test_has_member_resolved_from_ro():
    d = by_label["has member"]
    assert d.predicate_id == "RO:0002351" and d.family is PredicateFamily.TAXONOMY_STRUCTURE
    assert set(d.range_types) == {EntityType.PROTEIN, EntityType.PROTEIN_ISOFORM}
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/test_family_predicates.py -q`. Expected: FAIL (no `PROTEIN_FAMILY`).
- [ ] **Step 4: Implement** the vocab and spec edits, then run the two regeneration commands.
- [ ] **Step 5: Verify**
  - `uv run lcbkg schema export --check` and `uv run lcbkg predicates resolve --check` both pass;
  - the new tests pass;
  - `uv run pytest -q -m "not integration and not slow"` is all green.
- [ ] **Step 6: Commit** `feat(schema): add protein_family entity type and has member predicate (ADR 0010)`.

### Task 2: Family resolution module

**Files:**
- Create `src/lcbkg/sources/signor_families.py`.
- Create `tests/fixtures/signor/families_mini.csv`, with header `"SIGNOR ID";"PROT. FAMILY NAME";"LIST OF ENTITIES"` and these rows:

| Id | Name | Members | Outcome |
|---|---|---|---|
| `SIGNOR-PF1` | SYNFAM1 | `Q9ZZZ1, Q9ZZZ7` | human, accepted |
| `SIGNOR-PF2` | SYNFAM2 unresolved | `Q9ZZZ7, Q0ZZZ9` | rejected |
| `SIGNOR-PF3` | SYNFAM3 mixed | `Q9ZZZ1, P9ZZZ6` | rejected |
| `SIGNOR-PF4` | SYNFAM4 via secondary and isoform | `Q9ZZZ2, Q9ZZZ1-2` | accepted, 2 members |
| `SIGNOR-PF5` | SYNFAM5 ambiguous | `Q9ZZZ3, Q9ZZZ7` | rejected |
| `SIGNOR-PF6` | (two conflicting rows) | — | conflict |

- Modify `tests/fixtures/signor/README.md`: one line per fixture family.
- Test: `tests/unit/sources/test_signor_families.py`.

**Interfaces:**
- Consumes:
  - `Identity`, `ListEntry` and `complex_members` (signor_entities);
  - `Member`, `protein_curie` and `UNIPROT_RE` (signor_complexes).
- Produces:
  - `FAMILY_RE = re.compile(r"SIGNOR-PF\d+")`;
  - `@dataclass class FamilyResult`, with fields:
    - `taxa: dict[str, str]`;
    - `listed: set[str]`;
    - `members: dict[str, list[Member]]`;
    - `rejected: dict[str, tuple[str, str]]`;
    - `member_problems: list[tuple[str, str, str]]`;
  - `def build_families(entries: dict[str, ListEntry], identity: Identity) -> FamilyResult`.

- [ ] **Step 1: Write failing tests**

```python
def test_family_taxa_and_rejections():
    entries, conflicts = read_entity_list(FIXTURE.read_text())
    out = build_families(entries, IDENTITY)
    assert conflicts == ["SIGNOR-PF6"]
    assert out.taxa == {"SIGNOR-PF1": HUMAN, "SIGNOR-PF4": HUMAN}
    assert {k: v[0] for k, v in out.rejected.items()} == {
        "SIGNOR-PF2": "family_taxon_undetermined",
        "SIGNOR-PF3": "family_taxon_undetermined",
        "SIGNOR-PF5": "family_taxon_undetermined",
    }
    assert "Q0ZZZ9 (unresolved_identifier)" in out.rejected["SIGNOR-PF2"][1]
    assert "Q9ZZZ3 (ambiguous_secondary_accession)" in out.rejected["SIGNOR-PF5"][1]


def test_family_members_resolved():
    out = build_families(...)
    assert [m.curie for m in out.members["SIGNOR-PF4"]] == [
        "uniprot:Q9ZZZ1",
        "uniprot.isoform:Q9ZZZ1-2",
    ]
    assert all(
        m.entity_type in {EntityType.PROTEIN, EntityType.PROTEIN_ISOFORM}
        for ms in out.members.values()
        for m in ms
    )


def test_non_uniprot_member_blocks():  # inline ListEntry with "CHEBI:15422"
    assert (
        build_families({"SIGNOR-PF9": entry}, IDENTITY).rejected["SIGNOR-PF9"][0]
        == "family_taxon_undetermined"
    )
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_signor_families.py -q`. Expected: FAIL (import error).
- [ ] **Step 3: Implement** `build_families`.
  - Members are only UniProt accessions or isoform ids (`UNIPROT_RE` on the base accession). Anything else blocks the family with code `unresolved_identifier`.
  - Resolution goes through `identity.resolve(protein_curie(value))`, with the same codes as `_Resolver.member`.
  - Rejection detail format follows `build_complexes`: `"member taxa [...]; unresolved members [...]"`.
  - A duplicate member after resolution goes to `member_problems` as `duplicate_member`.
- [ ] **Step 4: Run** the tests. Expected: PASS. Then run `uv run mypy` and `uv run ruff check .`.
- [ ] **Step 5: Commit** `feat(sources): resolve SIGNOR protein families and their taxa`.

### Task 3: SIGNOR adapter and complexes use families

**Files:**
- Modify `src/lcbkg/sources/signor_complexes.py`:
  - `build_complexes(entries, identity, registry, families: FamilyResult | None = None)`.
  - In `_Resolver.member`, a `FAMILY_RE` value gives:
    - `Member(f"signor:{v}", EntityType.PROTEIN_FAMILY)` if it is in `families.taxa`;
    - otherwise code `signor_entity_quarantined` if it is in `families.listed`;
    - otherwise `dangling_signor_entity`.
  - In `_Resolver.taxa`, a family member contributes `families.taxa[v]`. It must not be looked up in `identity.entities`.
- Modify `src/lcbkg/sources/signor.py`:
  - `normalize_signor(release, complexes_list, phenotypes_list, families_list, identity, ...)`: the new positional parameter comes after `phenotypes_list`.
  - Build families before complexes. As for complexes, add the conflicting family ids to `FamilyResult.listed`, so a conflicting family reads as quarantined, not dangling.
  - Remove `"proteinfamily"` from `UNSUPPORTED_TYPES`.
  - In `side()`, `"proteinfamily"` expects database `("SIGNOR",)` and returns `_Side(f"signor:{v}", EntityType.PROTEIN_FAMILY, taxon)`. The not-accepted cases use the same quarantined/dangling codes as complexes.
  - Emit:
    - one `protein_family` entity per accepted family: label = family name, taxon, `sources` = families snapshot line;
    - one evidence record per accepted family row, plus `has member` assertions (`Context()`, `EpistemicStatus.IMPORTED_CURATED`);
    - an entity `Quarantined` record per rejected family (record_type `"entity"`), plus the family conflicts.
  - Coverage gains `"families": {"accepted", "rejected", "member_problems"}` and `"family_membership_assertions"`.
  - `ADAPTER_VERSION = "signor-tsv/0.2.0"`.
- Modify `src/lcbkg/sources/commands.py`: `SIGNOR_LISTS = ("signor_complexes.toml", "signor_phenotypes.toml", "signor_families.toml")`; unpack the snapshots accordingly.
- Fixtures:
  - `tests/fixtures/signor/release_mini.tsv`: keep row X10 (`SIGNOR-PF1` → Q9ZZZ7). Add:
    - X30, with `SIGNOR-PF3` as subject (rejected family);
    - X31, with `SIGNOR-PF99` (not listed);
    - X32, a `proteinfamily` row with `DATABASE` = `UNIPROT`;
    - X33, with `SIGNOR-PF6` (conflicting family).
  - `complexes_mini.csv`: add `SIGNOR-C9`, "SYNC9 with family", members `Q9ZZZ7, SIGNOR-PF1`.
- Modify `docs/sources/signor.md`: family typing and membership, the new reasons, and the removal of families from the unsupported list.
- Test: `tests/unit/sources/test_signor.py`. Update the `result` fixture and `_query` helpers to pass `families_mini.csv`.

**Interfaces:**
- Consumes: Task 2 (`build_families`, `FamilyResult`, `FAMILY_RE`) and Task 1 (`EntityType.PROTEIN_FAMILY`, "has member").
- Produces:
  - `normalize_signor`, with the new 4th positional parameter;
  - coverage keys `families` and `family_membership_assertions`;
  - normalized data containing `protein_family` entities, which Task 4 consumes.

- [ ] **Step 1: Write failing tests**

```python
# in test_row_accounting_and_quarantine_reasons: X10 leaves the quarantine map; add
    "SIGNOR-X30": ("signor_entity_quarantined",),
    "SIGNOR-X31": ("dangling_signor_entity",),
    "SIGNOR-X32": ("unsupported_identifier_database",),
    "SIGNOR-X33": ("signor_entity_quarantined",),
def test_families_entities_and_membership(result, predicates):
    fam = {e.entity_id: e for e in result.entities if e.entity_type is EntityType.PROTEIN_FAMILY}
    assert set(fam) == {"signor:SIGNOR-PF1", "signor:SIGNOR-PF4"} and fam["signor:SIGNOR-PF1"].taxon_id == HUMAN
    members = {(a.subject_id, a.object_id) for a in result.assertions if _label(predicates, a.predicate_id) == "has member"}
    assert ("signor:SIGNOR-PF1", "uniprot:Q9ZZZ7") in members
    assert result.coverage["families"]["accepted"] == 2
    assert result.coverage["families"]["rejected"] == {"family_taxon_undetermined": 3}
def test_family_row_accepted_as_family_claim(result, predicates):
    a = _by_record(result)["SIGNOR-X10"]
    assert a.subject_id == "signor:SIGNOR-PF1" and _label(predicates, a.predicate_id) == "causally influences"
def test_complex_with_family_member(result, predicates):
    # SIGNOR-C9 accepted, human, has component signor:SIGNOR-PF1
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/sources/test_signor.py -q`. Expected: the new assertions FAIL.
- [ ] **Step 3: Implement** the adapter, complexes and CLI changes. Keep the family emission in `signor_families.py`, as helpers `family_entities(...)` and `family_membership(...)`, if `signor.py` would otherwise grow past ~700 lines.
- [ ] **Step 4: Run** the full unit suite, `mypy` and `ruff`. Expected: all green, including `test_combined_with_identity_passes_validation`, which checks that build validation and SHACL accept family entities.
- [ ] **Step 5: Commit** `feat(sources): import SIGNOR protein families and family-level claims (ADR 0010)`.

### Task 4: Families at path ends only in strict mode

**Files:**
- Modify `src/lcbkg/project/causal.py`: `CausalProjection` gains `node_types: Mapping[str, EntityType] = field(default_factory=dict, repr=False, compare=False)`, set from `types` in `project_causal`.
- Modify `src/lcbkg/query/paths.py`:
  - `CausalPath` gains `flags: tuple[str, ...] = ()`;
  - `PathResult` gains `pruned_family_intermediate: int = 0`;
  - the two caveat constants go here (exact strings in Global Constraints);
  - in `find_paths`, when `edge.target != target` and `node_types.get(edge.target) is EntityType.PROTEIN_FAMILY`:
    - in strict mode, do not enqueue the target, and increment the counter;
    - in permissive mode, enqueue it and mark the frontier;
  - in `_make_path`:
    - a family intermediate adds flag `family_intermediate` and `FAMILY_INTERMEDIATE_CAVEAT`, and forces `sign = None`;
    - any family endpoint adds `FAMILY_NODE_CAVEAT`.
  - Update the module docstring bullet list.
- Modify `src/lcbkg/query/commands.py`: serialize `flags` per path and `pruned_family_intermediate`, next to `pruned_mixed_context`.
- Modify `README.md`: one sentence in the `query paths` section.
- Test: `tests/unit/query/test_query.py`. Use the existing synthetic dataset helper there, adding entities X (protein), F (protein_family), Y (protein) and edges X→F, F→Y with known variables and signs.

**Interfaces:**
- Consumes:
  - `CausalProjection.node_types`;
  - `ContextMode` from `lcbkg.query.context`;
  - `projection.policy.context.mode`.
- Produces: `CausalPath.flags`, `PathResult.pruned_family_intermediate`, `FAMILY_NODE_CAVEAT` and `FAMILY_INTERMEDIATE_CAVEAT`.

- [ ] **Step 1: Write failing tests**

```python
def test_strict_never_passes_through_family():
    res = find_paths(project_causal(ds, reg), "X", "Y", max_length=3)
    assert res.paths == () and res.pruned_family_intermediate == 1
def test_strict_family_endpoint_kept_with_caveat():
    res = find_paths(project_causal(ds, reg), "X", "F", max_length=1)
    assert len(res.paths) == 1 and FAMILY_NODE_CAVEAT in res.paths[0].caveats
    assert res.paths[0].composed_sign == res.paths[0].edges[0].sign
def test_permissive_through_family_flagged_and_unsigned():
    res = find_paths(project_causal(ds, reg, ProjectionPolicy(ContextQuery(mode=ContextMode.PERMISSIVE, ...))), "X", "Y", max_length=3)
    (p,) = res.paths
    assert p.flags == ("family_intermediate",) and p.composed_sign is None
    assert FAMILY_INTERMEDIATE_CAVEAT in p.caveats
def test_membership_never_bridges():  # dataset also has F has-member X
    assert all(e.predicate_id != HAS_MEMBER for e in project_causal(ds, reg).edges)
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/query/test_query.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** as listed under Files.
- [ ] **Step 4: Run** the unit suite, `mypy` and `ruff`. Expected: green, and the existing path tests are unchanged.
- [ ] **Step 5: Commit** `feat(query): keep protein families at strict path ends; flag family intermediates (ADR 0010)`.

### Task 5: Real data, energy-stress store and question

Runs on the workstation: sync first, nice'd, detached with `.done` markers.

**Files:**
- Modify `tests/integration/test_signor_real.py`:
  - families exactly 88 accepted, `{"family_taxon_undetermined": 4}`;
  - row, entity and complex counts set from the first run.
- Modify `tests/integration/test_cq_energy_stress.py`: `CONTENT_HASH` and path expectations, only after the hand check in Step 4.
- Modify `docs/sources/signor.md` and `docs/reports/s2-02d-energy-stress.md`. The latter gets an "Addendum (S2-02e)": the new strict/permissive paths, an evidence table for each new edge, and the recovered counts.
- Modify `plan/S2-02-scoping.md`: S2-02e done.

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces: `data/normalized/signor/Oct2026`, regenerated, and `data/releases/energy-stress-s2-02d`, rebuilt.

- [ ] **Step 1: Re-normalize SIGNOR** with the same `--identity` set as before (UniProt human + rodents 2026_04). Record the coverage JSON: families, rows, quarantine reasons.
- [ ] **Step 2: Rebuild the store twice** (`lcbkg build --config configs/energy_stress.toml`, into two directories). Expected:
  - same content hash;
  - `cmp` gives SAME on every record file;
  - the only quarantined records are `secondary_id_shared`.
- [ ] **Step 3: Rerun the question.** Run strict and permissive `query paths --evidence` from `signor:SIGNOR-C15` to `signor:SIGNOR-C3` and to `signor:SIGNOR-PH31`, at max lengths 1–3. Diff them against the S2-02d answers.
- [ ] **Step 4: Hand-check every new edge** on a changed path against its release row: SIGNOR id, EFFECT, DIRECT, PMID, TAX_ID and sentence. Look up any new PMIDs in PubMed. Write the addendum.
- [ ] **Step 5: Update** the integration expectations and run the whole suite:
  - `uv run pytest -m integration`;
  - the full unit suite with coverage;
  - `/verify` (types, lint, contracts, pip-audit, secrets, prints).

  Expected: all pass.
- [ ] **Step 6: Commit** `test(signor): real-data family counts and energy-stress rerun (S2-02e)`. Report to the user, and merge `--no-ff` into `master` only on their go-ahead.
