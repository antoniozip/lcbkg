# ADR 0010: Protein families as a distinct entity type

**Status:** Accepted
**Date:** 2026-12-11
**Deciders:** user (option A chosen 2026-12-11). Details were drafted by the implementing agent; the user's approval of this ADR covers the items marked "implementer's call". The CQ answer changes (item 9) are hand-checked by the implementing agent and shown to the user before merge. No independent curator has reviewed them; this is a known limitation (AGENTS.md 3).

## Context

SIGNOR states many claims on **protein families**: named groups of UniProt proteins (AKT = 3 proteins, ERK1/2 = 2, FOXO = 4). A family claim says the group acts. It does not say which member acts, and the record cannot tell us more. ADR 0009 quarantined these rows (`unsupported_entity_type`) pending this decision.

Counts in the pinned data (families snapshot `snapshot-2026-12-10`, relations `Oct2026`):

| Fact | Count |
|---|---|
| Families | 92. Member counts run from 2 to 329. All members are UniProt accessions. |
| Families whose members all resolve to one taxon | 88, all human, counting primary accessions only (pre-decision estimate; 89 once secondary accessions resolve, see Validation) |
| Families with unresolved members | 4 (3 partly, 1 fully) by the same estimate; 3 after secondary-accession resolution |
| Relation rows using a family | 2,323 (1,456 as subject, 867 as object; 70 on both sides) |
| Rows where the family is the only unsupported entity type | 2,316 |
| … of which marked "inferred from family member(s)" | 475 (stay quarantined, ADR 0009) |
| Rows recoverable at most | about 1,840, before other quarantine reasons |
| Complexes with a family member | 16 (currently quarantined, taxon undetermined) |
| Most-used families | AKT (397 rows), ERK1/2 (352), FOXO (179), PKA (151), Gbeta (151), RPS6K (87) |

AKT and RPS6K sit next to mTORC1, so family claims bear on the energy-stress question (S2-02d).

## Decision

1. **New entity type `protein_family`.** It is a named collection of proteins as defined by a source. A claim on a family is about an unspecified member or members, never about each member. It is species-qualified: `taxon_id` is required, as for `protein_complex`. It is distinct from `protein_complex`: a complex's subunits act together, while a family's members are alternatives.
2. **Membership is non-causal.**
   - The family *has member* (`RO:0002351`, resolved by label from the pinned RO 2026-09-04) each listed protein.
   - The predicate is registered in the `taxonomy_structure` family. Domain is `protein_family`; range is `protein` and `protein_isoform`.
   - Each family row gives one evidence record, sourced from the families snapshot. Members are taken exactly as listed; none are added or removed.
3. **Taxon rule.**
   - A family's taxon is the single taxon of all its members, using the same rule as complexes.
   - If any member is unresolved, or the members span several taxa, the family is quarantined with every row that uses it. The quarantine reason reuses the complex reason where the meaning is the same.
   - Measured (S2-02e): 89 families accepted, 3 quarantined. The pre-decision estimate (88/4) ignored secondary accessions. SIGNOR-PF90 "HLA2 beta chain" lists P01912, now a UniProt secondary accession of P01911, which it also lists: the family is accepted and the repeat is reported as `duplicate_member`.
4. **Predicate domains and ranges.** `protein_family` is added to the domain and range of exactly these predicates, which today accept `protein_complex` (implementer's call, approved with this ADR):
   - the 12 causal predicates: the eight *directly/indirectly positively/negatively regulates activity/quantity of*, plus *directly regulates activity of*, *regulates activity of*, *regulates quantity of* and *causally influences*. "Directly" reads as: some member acts directly on the target;
   - *molecularly interacts with*;
   - the range of *has component* (item 5).

   It is **not** added to *part of* or *has part* (a family is not a part of anything), to localization, functional or biochemical predicates, or to *correlated with*: no current source needs them. Adding any of them later is a reviewed spec change. Nothing is added implicitly.
5. **Families inside complexes.** The range of *has component* gains `protein_family`. It reads: the complex includes some member of the family. For the complex taxon rule, an accepted family counts as a resolved member with the family's taxon. This recovers up to 16 complexes.
6. **Projection and query.**
   - Family-level edges enter the strict causal projection under the same rules as other edges: sign, known affected variable, compatible context.
   - **Families only at path ends in strict mode** (user decision, 2026-12-11). A strict path may start or end at a family, but never pass through one.
     - Two claims on the same family may concern different members (PDK1 → AKT may be about AKT1, AKT → TSC2 about AKT2), so a chain through a family need not be one mechanism.
     - Paths through a family appear only in exploratory (`--permissive`) mode. Each is flagged `family_intermediate` and gets no composed sign.
     - Strict answers will therefore miss chains where the same member acts at both steps. This is accepted as a recall loss.
   - There is **no traversal between a family and its members**. *has member* is non-causal, so it never enters the projection, and nothing expands a family into its members or collapses members into a family.
   - A query from AKT1 therefore does not reach AKT-family claims.
   - Path output gives each node's entity type and adds the caveat "family node: claim about an unspecified member; not a claim about each member".
7. **Still quarantined:**
   - the 475 family-inferred rows (no premises);
   - rows that also use a stimulus, fusion protein or antibody;
   - rows on quarantined families.
8. **Schema version.** This is an additive change within schema 0.1.0, recorded in this ADR and the data dictionary (implementer's call, open to review).
   - Every existing record stays valid.
   - No release has been published under 0.1.0.
   - A version bump would change every RDF IRI, which embeds `0.1`.
   - Code that predates this change will reject `protein_family` records.
9. **Store and question.**
   - The energy-stress store is rebuilt, and the question is rerun.
   - Changes to the answer (new strict or exploratory paths) are reported, with their evidence, in an addendum to the S2-02d report.
   - The CQ test's content hash and expectations are updated only after those changes are checked by hand.

## Alternatives considered

- **B. Copy each family claim onto every member.** "AKT inhibits TSC2" would become three protein claims. Rejected: it turns "some member" into "every member", which strengthens the claim (AGENTS.md 2). It may return later only as an opt-in, query-time inference, labeled as such.
- **Strict paths through a family.** One variant allows them, flagged and unsigned. Another treats families like any node. Both were rejected (user decision): a strict answer would contain chains whose middle step may be two different proteins.
- **Type families as `protein_complex`.** Rejected: a complex means the subunits act together; a family does not.
- **C. Keep families quarantined until they are mapped to an external classification** (e.g. PRO or InterPro family classes). Deferred, not rejected: such a mapping can be added later on top of this decision. Doing it first recovers nothing now, and each family needs curation.

## Rationale

The uncertainty in a family claim is about **which protein** acts, not about the claim's sign, affected variable or context. These are stated just as for a protein claim, so the claim can enter strict causal answers as long as its subject stays the family. Keeping families and members unconnected in the projection prevents the one real risk: reading a group claim as a claim about a specific member.

## Scientific and engineering consequences

- About 1,840 SIGNOR rows and up to 16 complexes become usable. The final number depends on the other quarantine reasons.
- Answers may contain family nodes; readers must not read them as claims about each member. The output caveat states this.
- Queries starting from a protein do not see family-level claims about the same protein. This is deliberate and is documented as a coverage limit.
- Affected files:
  - `EntityType` (contracts, generated JSON schema, SHACL shapes, data dictionary);
  - predicate spec and generated registry;
  - SIGNOR adapter and docs;
  - query output;
  - the energy-stress CQ test.

## Risks

- **Over-reading.** A reader may treat a family edge as applying to each member. Mitigations: the output caveat, the entity type shown on each node, and the documentation.
- **Label collisions.** Family labels (e.g. "AKT", "PKA") may look like gene symbols. Labels are never used for identity; the label resolver refuses ambiguous names (existing behavior).
- **Unstable grouping.** The family is SIGNOR's grouping in an unversioned, dated snapshot (ADR 0009). Membership may change between snapshots, and the snapshot hash records which version was used.
- **Experiments in another species.** Families are human-membered, but some rows report mouse or rat experiments. The existing per-edge flag `experimental_taxon_differs_from_entity_taxon` applies unchanged.

## Reversibility

Reversible by removing the enum value and requantining the rows. No identifiers of existing entities change. Stores built with family records must be rebuilt.

## Validation

- **Unit fixtures:**
  - one accepted family;
  - one family with an unresolved member (quarantined with its rows);
  - one family with members in two taxa (quarantined);
  - a complex with a family member;
  - a family-inferred row (still quarantined).
- **Projection controls:**
  - a family edge with a known variable and sign enters the strict projection;
  - a strict path may start or end at a family. Paths through a family are absent in strict mode; in permissive mode they are present, flagged `family_intermediate`, and carry no composed sign;
  - *has member* never enters it;
  - a path from a member protein does not reach a family-level edge, and a path from a family does not reach a member-level edge, through membership;
  - path output carries the family caveat.
- **Domain/range:** a family is refused where the spec does not allow it.
- **Real data (workstation integration test):**
  - accepted and quarantined family counts are exactly 89 and 3 (measured in S2-02e; the pre-decision estimate was 88 and 4). The inputs are pinned, so the counts are deterministic;
  - recovered rows and complexes are counted on the first run and recorded in `docs/sources/signor.md`. From then on they are exact test expectations, and any change is a regression to explain;
  - row accounting balances;
  - the rebuilt store is byte-identical across two builds;
  - CQ answer differences are hand-checked against the release rows.

## Open questions

- Opt-in, labeled expansion of family claims to members at query time.
- Mapping SIGNOR families to an external classification (PRO/InterPro).
- Whether other sources' family-like groupings (e.g. Reactome entity sets) should reuse this type. To be decided when those sources are added.
