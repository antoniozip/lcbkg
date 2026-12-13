# ADR 0012: Rhea reactions and ChEBI chemistry

**Status:** Proposed (Rhea S2-03a; ChEBI and SIGNOR S2-03b; store and reaction query S2-03c)  
**Date:** 2026-12-12  
**Deciders:** user (scope and SIGNOR overlap, 2026-12-12); agent drafted, unreviewed  
**Design:** `plan/S2-03-rhea-chebi-design.md`; plans `plan/S2-03a-rhea.md`, `plan/S2-03b-chebi-signor.md`, `plan/S2-03c-store-reactions.md`; report `docs/reports/s2-03-rhea-chebi.md`

## Context

PLAN.md Phase 2 lists ChEBI and Rhea as the chemistry and curated-reaction sources. The `ReactionEvent` contract (n-ary participants with roles, stoichiometry, direction and balance status) existed since S1-01, but no source produced it. The reaction competency question ("which reactions consume a metabolite, and which enzymes catalyse them") had no data.

The user decided two things on 2026-12-12:
- **Scope B:** all approved Rhea reactions, and ChEBI limited to the entities Rhea or SIGNOR cite plus their `is_a` ancestors.
- **ChEBI owns chemical entities:** SIGNOR stops creating `CHEBI:` entities (S2-03b).

## Decision

1. **Source.** Rhea release 143 (2026-11-04, CC BY 4.0). Three files are pinned by SHA-256 from the current-release directory: `rdf/rhea.rdf.gz`, `tsv/rhea-directions.tsv`, `tsv/rhea2uniprot_sprot.tsv`. The RDF is the only distribution with per-participant coefficients, transport sides and compound classes in one file.
2. **Master reactions only.** One `ReactionEvent` per **Approved** master reaction, `event_id = rhea:<id>`.
   - Preliminary and obsolete reactions are filtered and counted.
   - Directional and bidirectional ids are not records. The directions file is used only to check the catalysis rows.
   - The reaction hierarchy (a general reaction and its specific instances) is counted, not imported.
3. **No direction, no context.** A Rhea master reaction has unspecified direction, so `direction = unknown`.
   - Side L participants get role `reactant` and side R `product`. This is a naming convention for the two sides and does not imply direction.
   - The context is empty: Rhea reactions are context-free chemistry, not claims about a cell, taxon or compartment.
4. **Transport side, schema 0.2.0.** `Participant.location_side` (`in`|`out`) records Rhea's relative membrane side. `compartment_id` stays null.
   - The schema version is now 0.2.0. Records declaring 0.1.0 remain valid as long as they do not use the new field (`field_not_in_schema_version`).
   - The duplicate-participant key includes the side.
5. **Coefficients as stated.** Integers become `stoichiometry`.
   - `N`, `2n`, `N+1`, `N-1` leave it null and are kept as the evidence annotation `coefficient:<entity_id>|<role>[|<side>]`.
   - `balance_status` is `balanced` only when Rhea says balanced and every coefficient is known; `unbalanced` when Rhea says not balanced; otherwise `unknown`. No balance is computed.
6. **ChEBI resolution.** Small-molecule participants resolve against the ChEBI dataset (a chemistry `Identity`).
   - An unambiguous secondary id is rewritten to the primary id, and the cited id is kept as `cited_id:<primary>|<role>[|<side>]`.
   - An obsolete, ambiguous or unknown id quarantines the reaction (`unresolved_identifier`).
7. **Generic and polymer compounds.** These become `rheacomp:<number>` chemical entities with no taxon.
   - `rheacomp` is a project-local prefix: Bioregistry 0.16.1 registers no prefix for Rhea compounds (checked 2026-12-12).
   - A polymer's `underlyingChebi` is an `xref`, as asserted by Rhea.
   - A generic compound's reactive parts are `has part` existential restrictions (`OntologyRelation`). The `has part` domain gained `chemical_entity` for this.
   - Neither is a ChEBI identity.
8. **Catalysis.** For each Swiss-Prot accession present in the loaded UniProt datasets: one assertion per (protein, master reaction), "protein **capable of** reaction".
   - The predicate is looked up by label, and its range gained `reaction` and `transport_event`.
   - *Enables* (RO:0002327, which lists "catalyzes" as an alternative term in the pinned RO) was not chosen: it means the activity is realised, whereas Rhea/UniProt state a capability.
   - The protein's taxon is the context.
   - The `DIRECTION` values are kept as an annotation, and the cited accessions (`cited_accessions`) when one differs from the primary.
   - An obsolete or ambiguous accession quarantines the row (`unresolved_identifier`).
   - A row whose master disagrees with the directions file is quarantined (`master_mismatch`). Rows for proteins not loaded, or reactions not imported, are filtered and counted.
9. **Order with ChEBI.** ChEBI's seeds are read from the Rhea *raw* parse (`seed_chebi_ids`), so the order is Rhea parse → ChEBI → Rhea normalize → SIGNOR normalize. The real-release normalization therefore runs in S2-03b.
10. **ChEBI source.** ChEBI release 258 (2026-12-04), `chebi.obo.gz`, pinned by SHA-256 from the current ontology directory. The LICENSE file says CC BY 4.0 and the README says CC BY-SA 4.0; the LICENSE file is followed.
11. **Connected subset.** Seeds are the ChEBI ids cited by approved Rhea reactions and by SIGNOR (claim sides, complex members), read from the raw snapshots. The closure adds:
    - conjugate acid/base families, followed **transitively** in both directions;
    - then all `is_a` ancestors.

    The design said one hop. Transitive was chosen because ATP and ATP(4−) are two links apart in ChEBI 258 (ATP ↔ ATP(3−) ↔ ATP(4−)), and one hop would never connect SIGNOR's neutral forms to Rhea's pH 7.3 forms.
12. **ChEBI records.**
    - Chemical-entity entities carry the label and EXACT synonyms.
    - `is_a` becomes `subclass_of`.
    - Conjugate relations become existential restrictions, with relation ids taken from ChEBI's own typedefs (never identity mappings). Both ends must lie in the subset.
    - `alt_id`s become secondary-id mappings. A shared or primary `alt_id` is quarantined.
    - Formula, charge, other relationships, cross-references and roles are counted, not imported. Formula and charge need a contract field, which is deferred until balance checking needs them.
    - The dataset carries only ChEBI's manifest. The seed snapshots are listed as lineage in its coverage, because their manifests belong to the Rhea and SIGNOR datasets: a copy would collide at build (`duplicate_id`).
13. **SIGNOR no longer creates `CHEBI:` entities.** ChEBI ids on claim sides and complex members resolve against the ChEBI dataset; the argument is required.
    - Secondary ids are rewritten and counted, as for UniProt. The cited id stays recoverable from the evidence's raw record pointer.
    - An unresolved id quarantines the claim (`unresolved_identifier`) or blocks the complex. An ambiguous one uses SIGNOR's existing `ambiguous_secondary_accession`.
    - PubChem and RNAcentral entities are still created from SIGNOR.

## Alternatives considered

- TSV distribution: lacks coefficients and transport sides.
- Rhea's own ChEBI OWL snapshot: no version skew, but it is tied to Rhea's cycle and needs an OWL reader. Skew is handled instead by secondary-id resolution and quarantine.
- All four reaction ids as events: they duplicate the same chemistry and invite double counting.
- Transport side in `compartment_id`: "In"/"Out" are not compartments (AGENTS.md: never fill missing context).
- A new schema field without a version bump: old readers would reject new records silently.
- A `catalyst` participant per reaction: this would mix species-specific proteins into context-free events.

## Rationale

Every choice keeps the weaker truthful statement:
- no direction where Rhea gives none;
- no compartment where Rhea gives a relative side;
- capability rather than occurrence for catalysis;
- xref or has-part rather than identity for generic compounds.

Nothing is dropped silently: each input reaction and catalysis row is accepted, filtered or quarantined, and the counts add up.

## Scientific and engineering consequences

- Reaction queries must report that direction is unknown: a compound on side L is not established as consumed.
- Matching SIGNOR's neutral chemicals (e.g. ATP) to Rhea's pH 7.3 species (ATP(4−)) needs ChEBI's conjugate acid/base relations (S2-03b, opt-in in queries).
- Parsing the full RDF takes about 5 minutes and 2.6 GB of memory on the workstation (rdflib).
- Schema 0.2.0 means newly normalized datasets differ from older ones in their `schema_version` field.

## Risks

- Rhea ids are 5 digits today. The Bioregistry 0.16.1 `rhea` pattern is `^\d{5}$` and would reject 6-digit ids.
- The current-release URL changes at Rhea's next release. The workstation snapshot and `old_releases/143.tar.bz2` are the record.
- `rheacomp` may be superseded if Bioregistry registers a Rhea-compound prefix.

## Reversibility

The adapter is additive. Dropping Rhea removes its datasets; the contract field is optional. Changing the catalysis predicate means editing one label and regenerating.

## Validation

- Unit tests on a fixture cut from release 143 (`tests/fixtures/rhea/`), covering every compound class, symbolic coefficients, transport, statuses, secondary/obsolete ChEBI, catalysis accounting and order independence.
- An opt-in integration test checks the parser against the recon counts of the pinned release.

14. **Reaction query (S2-03c).** `lcbkg query reactions`:
    - Matching is exact by default.
    - Expansion is opt-in and reported per match: `conjugates` follows ChEBI conjugate links transitively; `subclasses` follows `subclass_of` descendants. No superclass expansion.
    - Catalysts are filtered strictly by taxon; reactions are never dropped for lacking one.
    - Every answer carries the direction-unknown and context-unknown caveats.
    - The two expansions start from the query term independently; they do not chain, so subclasses of conjugate forms are not added.
    - `--written-side left|right` filters on the side of the written equation (never called reactant or product), and adds a caveat saying so.
    - An unknown `--taxon` is rejected rather than answered with "no catalyst".
    - A non-chemical query term is rejected.
15. **Store (S2-03c).** `configs/energy_stress.toml` adds ChEBI 258 and Rhea 143 and uses the ChEBI-resolved SIGNOR output.
    - The bridge is regenerated with ChEBI as an extra `--identity` (typing only), into `…/a703ad47d18d-chebi258`.
    - Store `data/releases/energy-stress-s2-03c`, content hash `bfca1fb2…3838`; a second build gave the same hash and identical record files (only `build_run.json`, the run log, differs).

## Results (first real run, 2026-12-13)

- **ChEBI 258:** a 26,685-term subset of 219,229, from 15,402 seeds, none unresolved.
- **Rhea 143:** 18,612 reactions accepted, 0 quarantined, 35,638 catalysis assertions.
- **SIGNOR Oct2026:** all 1,315 cited ChEBI ids resolved (9 via secondary ids). Row accounting is unchanged, and 19 assertions changed identifier.
- **Store:** 669,612 records; quarantine only the 2,679 UniProt `secondary_id_shared`. The bridge has the same counts as before (1,142 claims, same skip reasons); claim ids were not compared.
- **Reaction CQ:** AMP matches 0 reactions exactly and 626 with conjugate expansion (148 with a human catalyst), including RHEA:12973 with 8 human adenylate kinases.
- Details are in `docs/sources/chebi.md`, `docs/sources/rhea.md` and `docs/reports/s2-03-rhea-chebi.md`.

## Open questions

- Use of Rhea's reaction hierarchy and directional ids in queries.
- Linking Rhea reactions to GO molecular functions through GO's `rhea` xrefs.
