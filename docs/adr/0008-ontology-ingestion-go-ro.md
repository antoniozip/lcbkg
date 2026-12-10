# ADR 0008: Ontology ingestion (GO, RO)

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (drafted during S2-01; requires review)

## Context

PLAN.md stage 1 sources start with GO and RO. They provide processes, molecular functions (activities), cellular components and the relation vocabulary needed for a real predicate registry and for ontology-hierarchy expansion of context queries (ADR 0005 open question). AGENTS.md 7 requires immutable pinned snapshots, manifests, strict parsing with quarantine, and no silent skipping; AGENTS.md 6 requires distinguishing OWL class axioms from assertion instances.

## Decision

1. **Snapshots (S2-01a).** Each source has a TOML config in `configs/sources/` naming the official dated release URL, the expected SHA-256 and size, the expected `data-version` header, license and citation pointer. `lcbkg source fetch` downloads to `data/raw/<resource>/<release>/` only if absent, verifies hash/size, makes files read-only and records retrieval time; it never overwrites. `lcbkg source manifest` builds the `SourceManifest` record from the local snapshot and fails if hash, size or `data-version` differ from the config. Network is used only by `fetch`; tests are offline.
   - GO: `https://release.geneontology.org/2026-08-05/ontology/go.obo` (GO release 2026-08-05; ontology `data-version: releases/2026-07-26`; CC BY 4.0). The PURL-dated path for the ontology version (`/go/releases/2026-07-26/`) returned 404, so the dated release-archive URL is pinned; the "current" URL served byte-identical content on retrieval.
   - RO: `http://purl.obolibrary.org/obo/ro/releases/2026-09-04/ro.obo` (resolves to the `v2026-09-04` tag; CC0).
2. **Parser (S2-01a).** A dependency-free streaming OBO 1.4 parser (`lcbkg.sources.obo`): quote- and escape-aware handling of `!` comments and trailing `{...}` modifiers, line numbers on every tag, stanza-level errors (a malformed stanza is returned with its errors for quarantine, never dropped), fatal errors only for unreadable headers. Chosen over `pronto`/`fastobo` to avoid a heavy dependency and to control error accounting; revisit if OWL-only sources are needed.
3. **GO normalization (S2-01b, planned).** Terms become `Entity` records typed by namespace (`biological_process`, `molecular_function` -> `molecular_activity`, `cellular_component`). Only EXACT synonyms become `synonyms` (other scopes are counted, not used for lookup). Obsolete terms are kept and flagged with `replaced_by`. `is_a` and `relationship` axioms become a separate class-level ontology-relation record type, never `Assertion`s, so class axioms such as GO "positively regulates" cannot enter causal projections. Relation identifiers are resolved through the `[Typedef]` xrefs inside the pinned file. `intersection_of` logical definitions are counted and not imported in this step.
4. **RO (S2-01c, planned).** RO relations are parsed into a catalog; the project predicate registry refers to RO relations by label and is resolved against the pinned file, so no RO identifiers are written from memory.

## Implementation notes (S2-01a, after independent review)

- **Snapshot integrity:** `fetch` holds an exclusive lock file, downloads to a unique temp file with a size cap, verifies SHA-256/size, makes it read-only and publishes it with `os.link` (cannot replace an existing file). Incomplete states (data without `RETRIEVED_AT`, or a stale `RETRIEVED_AT` without data) are refused and left for manual inspection. Config names (`resource`, `release`, `file_name`) are restricted to `[A-Za-z0-9][A-Za-z0-9._-]*` and the snapshot directory must resolve under the raw root; symlinked snapshots are rejected; `file://` URLs need an explicit test-only opt-in.
- **Verify-then-use:** `read_verified_text` hashes, decodes and returns the same bytes, so adapters never parse a file that changed after verification.
- **Provenance:** the manifest records the configured URL plus the redirect target (`RESOLVED_URL`; for RO the PURL resolves to the GitHub `v2026-09-04` tag), and the in-file version as the structured `SourceManifest.declared_version` (schema 0.1.0 additive field).
- **Parser rules:** stanza headers may carry `!` comments; several `id` tags, empty values and unknown stanza types are stanza errors. Quoted strings are recognised only for `def`, `synonym`, `property_value`, `xref`, `subsetdef`, `synonymtypedef`, `remark`; elsewhere `"` is literal. A trailing `{...}` is a modifier block only if it holds `key=value` pairs. Per OBO 1.4, an unescaped `!` ends a value even inside an unquoted IRI; the remainder is reported as the line comment. Dbxref descriptions and modifiers are preserved. Unknown escapes keep their backslash.

## Implementation notes (S2-01b, GO adapter)

- `lcbkg source normalize --config configs/sources/go.toml --output data/normalized/go/<release>` reads the hash-verified snapshot and writes a dataset directory (`entities.jsonl`, `ontology_relations.jsonl`, `mappings.jsonl`, `manifests.jsonl`) plus `adapter_quarantine.jsonl` and `coverage.json`; the directory is then built with `lcbkg build --config configs/go.toml` (release mode).
- Schema 0.1.0 additions: `Entity.obsolete` / `replaced_by` / `consider` (replacements only on obsolete entities) and the record type `OntologyRelation` (`subclass_of` without relation; `existential_restriction` with a relation resolved from the source's own `[Typedef]` xrefs; minted ids `lcbkg:o-…`; subject and object must be entity records). The prefix registry adds BFO and EC (Bioregistry 0.16.1).
- GO 2026-08-05 result (adapter `go-obo/0.2.0`): 48,340 terms -> 48,340 entities (30,885 processes, 12,855 molecular activities, 4,600 components; 10,248 obsolete), 73,634 ontology relations (57,456 `is_a`; 7,058 part_of, 2,939 regulates, 2,627 positively regulates, 2,624 negatively regulates, 743 has_part, 173 occurs_in, 13 happens_during, 1 ends_during), 3,646 alt_id mappings (`source_secondary_id`). One upstream defect is recorded, not hidden: `GO:0002391` has `consider: GO:000666` (not a valid GO id); the value is dropped and listed in `coverage.dropped_values`. Only EXACT synonyms are kept (76,964; BROAD/NARROW/RELATED counted). Xrefs are restricted to an allowlist (EC 4,835, reactome 7,747, rhea 7,876); citations (PMID) and other resources are counted and dropped. Typedefs `has_ontology_root_term` and `term_tracker_item` (annotation properties, unused in relationships) are reported as unresolved. Not imported, counted: `def`, `comment`, `intersection_of` (18,643), `disjoint_from`, `subset`, `property_value`, `created_by`, `creation_date`.
- Review hardening (adapter 0.2.0): duplicate/ambiguous/broken typedefs reported (never "last one wins"); `is_a`/`relationship` lines with modifiers or extra tokens quarantine the term (an `all_only` modifier would change the axiom's meaning); duplicate tag lines deduplicated and counted; duplicate term ids quarantined; alt ids that are primary ids or claimed by several terms yield no identity mapping (quarantined); relations to targets the adapter did not accept are quarantined (cascade); `[Instance]` and unknown stanzas are counted or quarantined; invalid `replaced_by`/`consider`/`alt_id` values are dropped with a record instead of quarantining the term; `PrefixRegistry.normalize` accepts only exact-case synonyms or case variants of the preferred prefix, never project-local prefixes, and synonym collisions fail registry loading; the dataset writer stages to a temporary sibling and renames, so no partial output remains. The real GO release triggers none of the structural checks (0 modifiers, exact token counts, 0 alt-id conflicts, 0 duplicate lines).
- GO `cellular_component` classes include protein-containing complex classes; they are typed `cellular_component` (GO classes), distinct from `protein_complex` entities from complex resources.
- GO "regulates" relations are class axioms (`OntologyRelation`) and never enter causal projections (tested).
- RDF: nested blank nodes get deterministic labels (parent, field, canonical content), so large builds no longer need RDF graph canonicalization; `serialize(..., canonicalize=True)` remains for foreign graphs.

## Alternatives considered

- `pronto` / `fastobo-py` parsers: more complete, but add dependencies and hide per-line error accounting.
- OWL/RDF-XML releases via RDFLib: larger, slower to parse, and unnecessary for the OBO-expressible subset used here.
- Importing ontology axioms as `Assertion`s: rejected (class axioms vs instance-level claims; leakage into causal projections).

## Consequences and risks

- The OBO subset parsed may miss OWL-only axioms; counts of unparsed/unsupported tags are reported.
- Release-archive URLs are GO-specific; other sources may need different pinning.
- Raw snapshots live in `data/raw/` on the workstation (not in git, not on cloud-synced storage).

## Validation

Parser unit tests on synthetic OBO text (quotes, escapes, comments, modifiers, malformed stanzas); snapshot tests with `file://` URLs; opt-in `integration` tests parse the real pinned snapshots when present.
