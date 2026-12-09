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
