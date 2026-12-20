# S3-02: regulatory projection (design)

Status: approved by the user on 2026-12-20. Option B chosen by the user on 2026-12-20.

## Intent
PLAN.md Phase 3 asks for "a regulatory projection distinguishing activities and quantities".
The causal export has one node per entity, so a graph tool chains a claim about an entity's
amount into a claim made by that entity, which no record supports.

## What the data says (release lcbkg-2026.12.0, all species)
- Affected property of the target: activity 13,863; abundance 6,795; concentration 2,012;
  process rate 1,142; not stated 9,083.
- Property of the source that acts: not stated on any causal claim.
- 1,271 targets have claims about both their activity and their amount.

## Approaches
- A: one node per (entity, property), nothing linked. Faithful, but no multi-step network.
- B (chosen): A plus an off-by-default, labelled assumption linking activity to outgoing claims.
- C: separate activity and amount graphs with entity nodes. Simple, but still chains silently.

## Design
`lcbkg project --kind regulatory [--assume-activity]`, GraphML. The causal export is unchanged.

**Claims.** Built on `project_causal` with the same policy, so inclusion, exclusion reasons,
`--taxon`, `--permissive`, `--include-unproven`, conflicts and contests behave as in the causal
export. Exactly one edge per included assertion, with the same attributes.

**Nodes.** One per (entity or event, property); id `<id>|<property>` (`|` cannot occur in a CURIE).
Attributes: `entity_id`, `variable`, plus the causal export's node attributes.
- Target: the claim's `object_variable`. In permissive mode a claim without one goes to `unknown`.
- Source: the claim's `subject_variable` if stated, else `unspecified`.
- Abundance and concentration stay separate, as recorded. Only nodes used by an edge are written.

**Assumption links (`--assume-activity`).** For each entity that has both an `activity` node and
an `unspecified` node, one edge `activity -> unspecified`:
`kind=assumption`, `assumption=acts_through_activity`, `sign=1`, no assertion or evidence ids.
Claim edges carry `kind=claim`.
- Activity only: never abundance, concentration, process rate, localization or unknown.
- Never for protein families: claims about a family may concern different members (ADR 0010).

**Graph data.** Counts of claim edges and assumption links, exclusion counts as in the causal
export, and notes: links are assumptions, not evidence; a path through one holds only under it;
edges in different contexts can meet at a node, so a path does not imply one cell or one context
(`lcbkg query paths` prunes mixed contexts, a graph tool does not).

**Errors.** `--assume-activity` with another `--kind` fails with exit code 2.

## Non-goals
No change to path search or the causal export; no composed signs, net effects or model rules;
no new predicates or schema change.

## Acceptance
Tests, written first:
1. An activity claim and an amount claim on one target give two nodes.
2. Without the flag there are no assumption edges, and no `activity` node has an outgoing edge.
3. With the flag, a link appears only where both nodes exist, and is marked as above.
4. No link for abundance or concentration, or for a protein family.
5. A stated `subject_variable` is used for the source node.
6. Claim edge ids equal the causal export's edge ids.
7. Output is byte-identical across two runs; the flag is rejected for other kinds.

Release run for human, with and without the flag: claim edges equal the causal export (16,409
with default options); record node, link and time figures. README gets a short section.

## Left to the builder
Module layout (likely `project/regulatory.py`, reusing `export.py` helpers) and attribute order.

## Release run (2026-12-20)
`lcbkg-2026.12.0`, `--taxon NCBITaxon:9606`, default options otherwise.

| Export | Nodes | Edges | File | Wall time |
|---|---|---|---|---|
| causal | 6,749 | 16,409 | 8.7 MB | 92 s |
| regulatory | 10,329 | 16,409 | 11.0 MB | 93 s |
| regulatory `--assume-activity` | 10,329 | 18,298 (16,409 claims + 1,889 links) | 11.4 MB | 94 s |

The three ran in parallel on a 32-core host with load about 34; peak memory was 3.0 GB each.

Nodes by property: unspecified 4,556, activity 3,177, abundance 2,158, concentration 438; the human
export has no process rate node.

Checked with NetworkX: both regulatory files hold the same assertion ids as the causal export;
without the flag no node has both incoming and outgoing edges; every link goes
`activity -> unspecified`, none carries assertion or evidence ids, and none is on a protein family
(41 families would otherwise have qualified).
