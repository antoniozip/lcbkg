# S2-03c Store integration and reaction query Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the energy-stress store with ChEBI, Rhea and the ChEBI-resolved SIGNOR output, regenerate the phenotype bridge, and answer "which reactions involve chemical X, and which enzymes catalyse them" with evidence and explicit, opt-in expansion.

**Architecture:**
- A new `query/reactions.py` reads reaction events, catalysis assertions and ChEBI relations from a loaded dataset or store. A `lcbkg query reactions` subcommand exposes it.
- The store config gains three inputs and swaps in the new SIGNOR and derived datasets.
- The integration CQ test moves to the new store.

**Tech Stack:** Python 3.11, existing `query/` and `store/` modules, pytest.

**Spec:** `plan/S2-03-rhea-chebi-design.md` (S2-03c section), ADR 0012.

## Global Constraints

- Rhea reactions have unknown direction and unknown context. Every reaction answer carries these caveats:
  - "direction unknown: a participant on the reactant side is not established as consumed";
  - "context unknown: Rhea reactions are chemistry, not claims about a cell, tissue or taxon".
- Expansion is opt-in and reported per match:
  - `conjugates`: follow ChEBI `is conjugate base of` / `is conjugate acid of` relations transitively;
  - `subclasses`: participants that are `subclass_of` descendants of the query class.

  Without expansion, only the exact entity id matches.
- Catalysts are filtered by `--taxon` strictly on the protein's taxon; no cross-species transfer. Without `--taxon`, all are listed with their taxon.
- Relation labels for expansion come from the ChEBI adapter (`CONJUGATE_LABELS`); no ids are written from memory.
- Existing stores and normalized datasets are not overwritten. New: `data/derived/signor-phenotype-go/a703ad47d18d-chebi258`, `data/releases/energy-stress-s2-03c`.
- Branch `feature/s2-03c-store-reactions`, stacked on `feature/s2-03b-chebi-signor` (head `be17345`). Neither is merged without the user's go-ahead.

## Rulings made while planning

1. **ChEBI is passed to `derive signor-phenotype-go` as an extra `--identity`.** The bridge types entities from every identity dataset, so chemical subjects stay `subject_outside_domain` (30) instead of becoming `subject_type_unknown`. No code change. Cost if wrong: none; it can become a named flag later.
2. **The derived directory is suffixed `-chebi258`.** The table-hash name alone would collide with the existing directory, and the convention is documentation, not code.
3. **`configs/energy_stress.toml` is updated in place** to the S2-03c inputs; the old store directory stays on disk. `test_cq_energy_stress.py` moves to the new store and its new content hash. Every CQ assertion there must still hold (SIGNOR claims differ only in 19 chemical assertion ids). Cost if wrong: the old store test history is in git.
4. **No superclass expansion.** Reactions defined on a broader class (e.g. "a primary alcohol" when asking about ethanol) are a further, weaker inference. Left for later (YAGNI).

## Review Focus

1. A query without `--expand` returns only exact-id participants. With `conjugates`, every extra match names the conjugate path.
2. `--taxon` never returns a catalyst of another species, and never silently drops the reaction itself (a reaction with no catalyst in that taxon is still returned, with an empty catalyst list).
3. A query term that is not a chemical entity (e.g. a protein) is rejected with a message, not answered with zero reactions.
4. An ambiguous label is rejected, listing the candidates (as `query paths` does).
5. The new store build is reproducible (two builds, identical content hash), and the bridge still yields 1,142 claims with unchanged skip reasons.

---

### Task 1: Reaction query

**Files:**
- Create: `src/lcbkg/query/reactions.py`, `tests/unit/query/test_reactions.py`.
- Modify: `src/lcbkg/query/commands.py` (`reactions` subcommand).

**Interfaces:**

```python
EXPANSIONS = ("conjugates", "subclasses")
CAVEATS = ...  # the two strings above


@dataclass(frozen=True)
class Match:
    entity_id: str
    via: str  # "exact" | "conjugate" | "subclass"
    path: tuple[str, ...]  # query id ... entity id
    role: str
    location_side: str | None


def reactions_for(
    dataset: Dataset,
    chemical_id: str,
    *,
    expand: frozenset[str],
    taxon_id: str | None,
    side: str = "any",
    capable_of: str,
) -> dict[str, Any]:
    ...
    # -> {"query": ..., "expanded_ids": {id: {"via":..,"path":[..]}}, "reactions": [...],
    #     "caveats": [...], "counts": {...}}
    # each reaction: event_id, event_type, direction, balance_status, matches[], participants[]
    #   (entity_id, label, role, stoichiometry, location_side), publication_ids,
    #   catalysts[] (protein, label, taxon_id, evidence_ids, directions)
```

The CLI is `lcbkg query reactions --input <dir> --chemical <id|label> [--expand conjugates] [--expand subclasses] [--taxon T] [--side reactant|product|any] [--predicates P] [--max-reactions N]`. It prints JSON with the input file hashes. A non-chemical or ambiguous query term exits 2 with a message.

- [ ] **Step 1: Write failing tests** on a synthetic dataset built in the test (`example:` ids):
  - three conjugate forms A0 ↔ A1 ↔ A2, a subclass B of class C, two reactions (R1 with A2, R2 with B), human and mouse catalysts of R1;
  - `test_exact_only_without_expand`;
  - `test_conjugate_expansion_reports_path`;
  - `test_subclass_expansion`;
  - `test_taxon_filters_catalysts_not_reactions`;
  - `test_side_filter`;
  - `test_caveats_always_present`;
  - `test_non_chemical_rejected`;
  - `test_cli_reactions` (on the S2-03a Rhea fixture output plus the ChEBI fixture output written to tmp, querying ATP with conjugates);
  - `test_cli_ambiguous_label`.
- [ ] **Step 2–4:** RED, implement, GREEN; full unit suite.
- [ ] **Step 5: Commit** `feat(query): reactions involving a chemical, with opt-in conjugate/subclass expansion`.

### Task 2: Store and bridge rebuild

**Files:**
- Modify: `configs/energy_stress.toml`.
- Create: none in git besides the config; data on the workstation.

- [ ] **Step 1: Regenerate the bridge** (detached). Run `derive signor-phenotype-go --signor data/normalized/signor/Oct2026-chebi258 --go … --identity <uniprot ×2> --identity data/normalized/chebi/258 --output data/derived/signor-phenotype-go/a703ad47d18d-chebi258`. Expected: derived 1,142; skipped `{not_exact: 335, subject_outside_domain: 30}`; rows by review all accepted (225).
- [ ] **Step 2: Update the config.** Inputs become UniProt ×2, `signor/Oct2026-chebi258`, `go/2026-08-05`, `chebi/258`, `rhea/143` and the new derived directory. Update the header comment. Build twice, to `data/releases/energy-stress-s2-03c` and to `temp/…-repro`, and compare the content hashes. Expected: identical, with quarantine only `secondary_id_shared` 2,679.
- [ ] **Step 3: Commit** `build(config): energy-stress store with ChEBI, Rhea and ChEBI-resolved SIGNOR`.

### Task 3: Competency questions on the new store

**Files:**
- Modify: `tests/integration/test_cq_energy_stress.py` (new STORE path and CONTENT_HASH; the SIGNOR coverage path becomes `Oct2026-chebi258`; all existing assertions kept).
- Create: `tests/integration/test_cq_reactions.py`.

- [ ] **Step 1: Write the reaction CQ tests.** Ids are looked up by label in the store, never written from memory.
  - AMP (the SIGNOR form): without expansion, no Rhea reaction matches the neutral id. With `conjugates`, there are reactions, each match is via conjugate, and the matched id has a pH 7.3 form label.
  - An adenylate-kinase-type reaction (participants labelled ATP(4-), AMP(2-), ADP(3-)) is among them, with at least one human catalyst carrying evidence.
  - With `--taxon NCBITaxon:9606`, every catalyst is human.
  - The caveats are present.
  - Negative control: querying a protein label is rejected.
- [ ] **Step 2: Run** both CQ files on the workstation. Expected: PASS.
- [ ] **Step 3: Commit** `test(cq): reaction competency question and energy-stress CQs on the S2-03c store`.

### Task 4: Report and docs

**Files:**
- Create: `reports/s2-03-rhea-chebi.md` (inputs and hashes, counts, bridge unchanged, store hash and reproducibility, the reaction CQ answer for AMP with its caveats, limitations).
- Modify: `README.md` (reaction query example), ADR 0012 (status, S2-03c results), `docs/sources/chebi.md` (bridge identity note).

- [ ] **Step 1: Write** the report and docs from the measured numbers.
- [ ] **Step 2: Run** `sh temp/verify.sh`. Expected: everything passes.
- [ ] **Step 3: Commit** `docs: S2-03 report, README reaction query, ADR 0012 results`.
