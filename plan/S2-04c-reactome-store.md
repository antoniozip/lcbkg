# S2-04c Reactome in the store, queries and competency questions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the energy-stress store with Reactome (all species) and the Reactome-seeded ChEBI; make `query reactions` source-aware; add `query pathways`; pin competency questions; report.

**Architecture:**
- `query/reactions.py` gains:
  - per-source caveats: Rhea → direction and context unknown; Reactome → direction and compartments as curated, taxon = the event's curated species;
  - catalysts that are event participants (Reactome) beside "capable of" assertions (Rhea).
- A new `query/pathways.py` lists the pathways containing the reactions an entity takes part in.
- `configs/energy_stress.toml` adds the Reactome datasets and switches ChEBI to `258-reactome`.

**Spec:** `plan/S2-04-reactome-design.md` (S2-04c section), ADR 0013.

## Global Constraints

- **Source of an event** = its id prefix: `rhea:` or `reactome:`. Caveats are per source, and Rhea's stay as in S2-03c.
- **Taxon filter.** `--taxon` keeps Rhea catalysts of that taxon. For Reactome, it keeps events whose context taxon is that taxon; their participant catalysts carry their own entity taxon. Reactions without an event taxon (Rhea) are never dropped by `--taxon`.
- **`query pathways --entity X`:**
  - matches participants equal to X, Reactome entities whose `xrefs` contain X (a UniProt protein), and complexes or sets that contain a match through *has component* / *has member* (transitive, path reported);
  - then pathways via *part of*, transitively up the hierarchy;
  - a ChEBI chemical may use `--expand conjugates`;
  - every match reports how it was reached;
  - caveat: pathway membership is curated structure, not evidence that the entity is required or active in the pathway.
- **Stores.** The new store is `data/releases/energy-stress-s2-04c`; the old `energy-stress-s2-03c` is not overwritten. The energy-stress and reaction CQ tests move to the new store; Rhea-side expectations stay as pinned.
- Branch `feature/s2-04c-reactome-store` from master `1d37a6f`.

## Review Focus

1. A Reactome reaction answer never carries the Rhea "direction unknown" caveat, and a Rhea answer never claims a stated direction.
2. `--taxon` on a Reactome event of another species drops that event, not Rhea events.
3. `query pathways` for a UniProt protein finds pathways through a complex containing one of its Reactome forms, and reports the path.
4. Pathway ancestry stops at the top; cycles cannot loop.
5. Store build reproducible; quarantine only the known identity records.

---

### Task 1: Source-aware reaction query

**Files:** `src/lcbkg/query/reactions.py`, `tests/unit/query/test_reactions.py`.

- [ ] **Step 1: Failing tests** on a synthetic dataset that adds a `reactome:` event with stated direction, compartments, a catalyst participant (proteoform of human taxon) and context taxon human, plus a mouse `reactome:` event:
  - per-reaction `source` and `caveats`;
  - participant catalysts listed with their taxon;
  - `--taxon` human drops the mouse Reactome event but keeps Rhea events;
  - the top-level caveats list both sources' caveats only when both occur.
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(query): source-aware reaction answers (Rhea, Reactome)`.

### Task 2: Pathway query

**Files:** create `src/lcbkg/query/pathways.py`, `tests/unit/query/test_pathways.py`; modify `src/lcbkg/query/commands.py` (`pathways` subcommand).

**Interfaces:**

```python
def pathways_for(
    dataset: Dataset,
    entity_id: str,
    *,
    predicates: PredicateRegistry,
    taxon_id: str | None,
    expand: frozenset[str],
) -> dict[str, Any]:
    ...
    # -> {"query", "matched_entities": {id: {"via", "path"}}, "reactions": [...],
    #     "pathways": [{"pathway", "label", "direct": bool, "via_reactions": [...],
    #                   "ancestry": [...]}], "caveats": [...], "counts": {...}}
```

The CLI is `lcbkg query pathways --input <dir> --entity <id|label> [--taxon T] [--expand conjugates]`.

- [ ] **Step 1: Failing tests** (synthetic dataset: protein P, Reactome form F with xref P, complex C has component F, reaction R with participant C part of pathway W1, W1 part of W2):
  - P → W1 (direct) and W2 (ancestor), with the path P→F→C→R→W1;
  - a chemical with conjugates;
  - an unknown entity is rejected;
  - a pathway cycle terminates;
  - CLI JSON output.
- [ ] **Step 2–4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(query): pathways containing an entity's reactions`.

### Task 3: Store and competency questions

**Files:** `configs/energy_stress.toml`, `tests/integration/test_cq_energy_stress.py`, `tests/integration/test_cq_reactions.py`, new `tests/integration/test_cq_reactome.py`.

- [ ] **Step 1:** Update the config (inputs + Reactome species and shared datasets; ChEBI `258-reactome`). Build twice (store + `temp/` repro) and compare. Expected: identical hash; quarantine only `secondary_id_shared` 2,679.
- [ ] **Step 2:** Move both existing CQ tests to the new store and hash. The reaction CQ pins the Rhea-only counts (unchanged: 626/148 via `source == rhea`) and adds the Reactome counts for AMP.
- [ ] **Step 3: Reactome CQ tests, measured on the store:**
  - the AMPK heterotrimer (R-HSA-380961) components in the cytosol, each a proteoform of an AMPK subunit with a UniProt xref;
  - the pathways containing AMP reactions, including "Energy dependent regulation of mTOR by LKB1-AMPK";
  - `query pathways` for a UniProt AMPK subunit reaches that pathway through the complex;
  - negative controls: the inferred event R-MMU-68610 is absent; a curated mouse event keeps the mouse taxon.
- [ ] **Step 4: Commit** `build(config): energy-stress store with Reactome; Reactome competency questions`.

### Task 4: Report and docs

- [ ] `docs/reports/s2-04-reactome.md` (inputs, store, counts, CQ answers, limitations); README (`query pathways`, the store); ADR 0013 status and results. Run `verify.sh`; all pass.
- [ ] **Commit** `docs: S2-04 Reactome report, README, ADR 0013`.
