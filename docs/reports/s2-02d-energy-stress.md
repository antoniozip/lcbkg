# S2-02d: energy stress (AMPK) → autophagy, with an evidence trace

**Date:** 2026-12-10 · **Backlog:** PLAN.md 10, item 8 (S2-02) · **Question:** CQ3, narrowed (`plan/S2-02-scoping.md`): *in human, which signed causal mechanisms connect energy stress (AMPK) to autophagy, and what evidence supports or challenges each step?*

**Scope of the claims made here.**
- The results are **candidate mechanisms from curated records**: SIGNOR curation of the cited literature.
- They are not validated causal chains, not net biological effects, and not evidence that the steps occur together in one cell.
- This report states what the records say and how the system treats them. It adds no biological claim of its own.

## 1. Inputs and build

| Input | Version | Role |
|---|---|---|
| UniProtKB/Swiss-Prot human, rodents | 2026_04 | protein identity and taxon (S2-02b) |
| SIGNOR relations + complex/phenotype lists | Oct2026; lists `snapshot-2026-12-10` | curated signed relations (S2-02c) |
| GO | 2026-08-05 | classes and class axioms |
| Predicate registry | RO 2026-09-04, 36 predicates | relation semantics |

```bash
lcbkg build --config configs/energy_stress.toml --output data/releases/energy-stress-s2-02d
```

| Build fact | Value |
|---|---|
| Records accepted | 455,210: 147,927 entities, 35,430 assertions, 40,641 evidence, 157,572 mappings, 73,634 ontology relations, 6 source manifests |
| Records quarantined | 2,679, all `secondary_id_shared` (ambiguous UniProt secondary accessions, by design) |
| Content hash | `821870bb2c2c8001312031358f80a1237fd8d6fa4e0d19ad742cc004f326f419` |
| Second build | byte-identical: same content hash, same `build_manifest.json`, same record files (gate G2; checked manually on the workstation with `cmp`, not by an automated test) |
| Settings | RDF and SHACL off for this store (canonical JSONL is the queried artifact). The store is therefore **not release-ready** (`release_ready: false`): SHACL was not run, and 2,679 records are quarantined. It is an analysis store, not a data release. |
| Time | ~7 min, 1.9 GB peak, on a workstation at load ~40 |

The store's queries resolve entities by name: AMPK = SIGNOR complex `SIGNOR-C15` (human, taxon from its UniProt members), mTORC1 = `SIGNOR-C3`, Autophagy = SIGNOR phenotype `SIGNOR-PH31`. The label "Autophagy" also matches GO:0006914 (a biological process). The two are not merged by name, so a label query is refused as ambiguous and the phenotype must be named by its identifier.

## 2. Answers

Query: `lcbkg query paths --input <store> --predicates ontologies/predicates/lcbkg_predicates.jsonl --source signor:SIGNOR-C15 --target signor:SIGNOR-PH31 --taxon NCBITaxon:9606 [--permissive] --evidence`.

### Strict, human context

- **AMPK → mTORC1 (≤1 step): one edge.** AMPK *directly negatively regulates activity of* mTORC1 (RO:0002449): sign −1, direct, affected variable = activity, context human.
  - Supported by 3 SIGNOR records (table below). Not disputed.
  - 4 other assertions into mTORC1, from any subject, are excluded as `incompatible:taxon_id` (non-human experiments). None of them enters the human answer.
- **AMPK → Autophagy (≤3 steps): no path.** No assertion into the Autophagy phenotype enters the strict projection.
  - All 10 assertions into it are excluded as `affected_variable_unknown`: SIGNOR states effects on phenotypes without an affected variable, and nothing is filled in (user decision, ADR 0009).
  - 2 of the 10 also carry `unknown:taxon_id`.
  - Output field `excluded_into_target` reports the number of assertions, their reasons (an assertion may have several) and the reason combinations.

### Permissive, human context (unknown context or variable included, flagged)

**≤2 steps: 2 paths.**
1. AMPK ⊣ mTORC1 → Autophagy. The last step is *causally influences*, sign −1, variable unknown, 1 record.
2. AMPK → ULK1/Atg13/Fip200 complex → Autophagy. The first step *directly positively regulates activity of*; the last step *causally influences*, +1, variable unknown.

**≤3 steps: 5 paths.**
- The two above.
- AMPK ⊣ mTORC1 ⊣ ULK1 complex → Autophagy.
- AMPK → ULK1 complex ⊣ mTORC1 → Autophagy.
- One path through PAQR3 and the Vps34 complex I whose last step has an **unknown** experimental taxon. It is flagged `unknown_context:taxon_id`, never counted as human.

**No composed sign.** No permissive path gets an overall sign (AGENTS.md 9). Two rules block it, each sufficient on its own:
- a path of several edges whose final edge has an unknown affected variable gets no composed sign (rule added in S2-02d after review);
- at each join, the upstream edge's affected variable must match the downstream edge's subject variable, and SIGNOR states no subject variable.

A one-edge path keeps its own stated sign. In particular, "AMPK ⊣ mTORC1 ⊣ autophagy, hence AMPK promotes autophagy" is **not** asserted by the system. It would be an inference across an unknown variable and a mechanism-agnostic step.

## 3. Evidence per edge (CQ6), hand-checked

Every evidence record on these paths was checked against its release row: SIGNOR id at the recorded line, EFFECT, DIRECT, PMID, TAX_ID and sentence (automated in `tests/integration/test_cq_energy_stress.py`, including that no evidence record is missing). The publications were looked up in PubMed on 2026-12-10. The integration tests need the local store and snapshots, so they ran on the workstation only, not in routine CI.

| Edge | SIGNOR record | Publication | Kind | Statement (SIGNOR sentence, abridged) |
|---|---|---|---|---|
| AMPK ⊣ mTORC1 (direct, activity) | SIGNOR-216430 | Gwinn DM et al. *Mol Cell* 2008;30(2):214-26, PMID 18439900, doi:10.1016/j.molcel.2008.03.003 | primary study | "The phosphorylation of raptor by ampk is required for the inhibition of mtorc1 and cell-cycle arrest induced by energy stress." |
| AMPK ⊣ mTORC1 | SIGNOR-216422 | Jung CH et al. *FEBS Lett* 2010;584(7):1287-95, PMID 20083114, doi:10.1016/j.febslet.2010.01.017 | review | "…ampk can inhibit mtorc1 independently of tsc2 by phosphorylating raptor at ser863." |
| AMPK ⊣ mTORC1 | SIGNOR-209862 | Dunlop EA, Tee AR. *Biochem Soc Trans* 2013;41(4):939-43, PMID 23863160, doi:10.1042/BST20130030 | review | "AMPK inhibits mTORC1 through two means: first, through phosphorylation of TSC2…" |
| mTORC1 → Autophagy (variable unknown, DIRECT = f) | SIGNOR-209922 | Dunlop & Tee 2013 (as above) | review | "…autophagy was switched off when mTORC1 was active and … inhibition of mTORC1 was a potent autophagy inducer." |

**Assessment.**
- The direct AMPK ⊣ mTORC1 activity edge is supported by one primary study (raptor phosphorylation) and two reviews. The three records are not independent replications: the reviews summarise primary work.
- The mTORC1 → autophagy step rests on a **single review sentence**, and that review is also one of the AMPK ⊣ mTORC1 sources.
- **Challenging evidence:** none was found in a compatible human context. The AMPK ⊣ mTORC1 edge is not disputed: no opposite-sign or negated claim in a compatible context.

## 4. Negative controls (all pass)

In the strict human projection of the whole store:

| Control | Result |
|---|---|
| Edge context | every edge is human |
| Affected variable | every edge's variable is known |
| Predicate | every edge's predicate is causal |
| Sign | every edge carries a sign |
| "form complex" (*molecularly interacts with*) | never appears |
| Variable-unknown / unknown-effect edges (*causally influences*) | never appear |

Mouse-experiment edges are excluded by context; a human answer never includes them silently.

## 5. Limitations and follow-ups

- **Phenotype edges block strict paths.** Strict paths into SIGNOR phenotypes are impossible by construction, because no affected variable is stated. Recovering them needs a curated phenotype → GO process mapping with a stated variable (e.g. process rate). That is a curation decision, not an adapter default.
- **Species normalization.** 3,996 SIGNOR rows state a non-human experiment on human UniProt entries. `query paths` flags such edges per edge (`experimental_taxon_differs_from_entity_taxon`). The entity lookup restricts identifiers to the query taxon, so a mouse-context query cannot start from those human accessions.
- **Coverage gaps.** Protein families, stimuli (e.g. Starvation) and fusion proteins are not represented (2,752 rows), pending an entity-type decision. "Energy stress" is therefore entered at AMPK, not at a stimulus.
- **Query latency.** Each `lcbkg query paths` call loads and verifies the 455k-record store. On the loaded workstation one CLI query took about 10 minutes. Indexed storage or a persistent query process is future work (PLAN.md backend criteria).
- **Identity set.** The SIGNOR dataset must be normalized against the same UniProt datasets the store contains. The CQ test checks this for this store; build-time enforcement (identity snapshot ids in the SIGNOR dataset's manifest) is follow-up work.
- **Review status.** Curated mappings and predicate semantics are unreviewed (ADR 0009, predicate spec); this report was hand-checked by the implementing agent, not by an independent curator.

## Addendum (S2-02e, 2026-12-11): protein families

ADR 0010 types SIGNOR protein families as `protein_family` entities. A claim on a family concerns an unspecified member and is never copied to the members. In strict mode a family may start or end a path but is never an intermediate. The store was rebuilt from the re-normalized SIGNOR dataset (adapter `signor-tsv/0.2.0`), with the same UniProt, GO and SIGNOR release inputs plus the families snapshot.

| Build fact | S2-02d | S2-02e |
|---|---|---|
| SIGNOR rows accepted / quarantined | 39,975 / 3,752 | 42,281 / 1,446 |
| Families accepted / rejected | not typed | 89 / 3 (`family_taxon_undetermined`); 1 `duplicate_member` (SIGNOR-PF90 lists P01911 and its secondary accession P01912) |
| Complexes accepted | 666 | 682 (16 recovered: they list a family member) |
| Store records accepted | 455,210 | 460,389 (148,033 entities, 38,091 assertions, 43,052 evidence, 157,572 mappings, 73,634 ontology relations, 7 source manifests) |
| Quarantined | 2,679 `secondary_id_shared` | unchanged |
| Content hash | `821870bb…f419` | `202c94d5a28b6b6d6fa0344f52d995fc4219eedde6f45055899972cf0b88732f`; a second build is byte-identical (`cmp`, all record files and `build_manifest.json`) |

**The answer to the question is unchanged.**
- Strict AMPK ⊣ mTORC1: the same single edge, supported by the same three records.
- Strict AMPK → Autophagy: no path; the same 10 exclusions into the phenotype. Strict mode never passes through a protein family: the ≤3-step search pruned 5 steps that would have continued through a family (1 at ≤2 steps: AMPK → FOXO, the only family one step from AMPK in the strict projection). Last steps into a family, which could not have reached the target, are not counted.
- Permissive: the same 2 paths at ≤2 steps and 5 at ≤3 steps, none with a composed sign.
- Two more non-human assertions into mTORC1 are now excluded by context (6 instead of 4). Both were recovered by this step: a mouse AKT-family row (SIGNOR-252817), and a mouse row on SMAD1/5/8/SMAD4 (SIGNOR-256487), a complex with a family member.

**New family-level edges next to the question's entities (strict, human).** Each was hand-checked against its release row, and the publications were looked up in PubMed on 2026-12-11.

| Edge | SIGNOR records | Publication | Note |
|---|---|---|---|
| AMPK → FOXO (*directly positively regulates activity of*) | SIGNOR-252880 to 252885 (6 rows) | Greer EL et al. *J Biol Chem* 2007;282(41):30107-19, PMID 17711846, doi:10.1074/jbc.M705325200 | Primary study on **FOXO3**, phosphorylated by AMPK at six sites. The six rows are not independent replications. SIGNOR states the claim on the FOXO family; it is kept there, not assigned to FOXO3. |
| AMPK → FOXO | SIGNOR-252889 | Greer EL et al. *Curr Biol* 2007;17(19):1646-56, PMID 17900900, doi:10.1016/j.cub.2007.08.047 | A *C. elegans* study (DAF-16). The cited sentence restates the mammalian finding; SIGNOR records TAX_ID 9606. Kept as stated. |
| RPS6K → mTORC1 (*directly positively regulates activity of*) | SIGNOR-252796 | Roux PP et al. *PNAS* 2004;101(37):13489-94, PMID 15342917, doi:10.1073/pnas.0405659101 | RSK1 phosphorylates tuberin (TSC2), increasing mTOR signaling. SIGNOR marks the effect on mTORC1 as direct although the stated mechanism goes through TSC2. This is a curation question for SIGNOR, not changed here. |
| mTORC1 → RPS6K (*directly positively regulates activity of*) | SIGNOR-255842 | Saitoh M et al. *J Biol Chem* 2002;277(22):20104-12, PMID 11914378, doi:10.1074/jbc.M201745200 | mTOR phosphorylates S6K1 at Ser371 in vitro. |
| AKT → mTORC1 (*directly positively regulates activity of*) | SIGNOR-217586 | Nascimento EBM et al. *Cell Signal* 2010;22(6):961-7, PMID 20138985, doi:10.1016/j.cellsig.2010.02.002 | PKB/Akt phosphorylates PRAS40 (an mTORC1 component) at Thr246. |

None of these edges lies on an AMPK → Autophagy path. RPS6K and AKT appear here as families, and a strict path never passes through a family, so for example AMPK → FOXO → … is not chained.
