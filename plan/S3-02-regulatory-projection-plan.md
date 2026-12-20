# S3-02 Regulatory Projection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `lcbkg project --kind regulatory [--assume-activity]` writes a GraphML graph with one node per (entity or event, affected property).

**Architecture:** A new builder turns an existing `CausalProjection` into a `Graph`. It shares edge and summary attributes with `causal_graph`. The assumption links are added by the builder only, never by the projection.

**Tech Stack:** Python, existing stdlib GraphML writer, pytest. No new dependency.

**Spec:** `plan/S3-02-regulatory-projection.md`

## Global Constraints
- The causal export's output does not change (byte-identical for the same input).
- Node id `<id>|<property>`; source property is `subject_variable` or `unspecified`; a missing `object_variable` is `unknown`.
- Claim edges: `kind=claim`. Links: `kind=assumption`, `assumption=acts_through_activity`, `sign=1`, no assertion or evidence ids.
- Links are `activity -> unspecified` only, never for `protein_family`.
- No schema, predicate, path-search or projection-policy change.
- `uv` is at `~/.local/bin`; mypy and ruff stay clean.

## Review Focus
- A claim by an entity on itself: kept; with the flag it forms a cycle with the link, and no error.
- A projection with no edges: a valid graph with no nodes or links.
- A permissive-mode `unknown` target node is never linked.
- A disputed claim stays marked `disputed=True`.
- A stated `subject_variable=activity`: that node emits the claim without the flag, and gets no self-link.

### Task 1: Builder and CLI

**Files:**
- Create: `src/lcbkg/project/regulatory.py`, `tests/unit/project/test_regulatory.py`
- Modify: `src/lcbkg/project/export.py`, `src/lcbkg/project/commands.py`, `README.md` ("Graph export")

**Interfaces:**
- Consumes: `project_causal(...) -> CausalProjection`, `CausalEdge`, `Graph`.
- Produces, in `export.py`: `edge_data(edge: CausalEdge, disputed: frozenset[str]) -> dict[str, Any]` and `summary_data(projection: CausalProjection, name: str) -> dict[str, Any]`, both extracted from `causal_graph`, which then uses them with `name="causal"`.
- Produces, in `regulatory.py`: `regulatory_graph(dataset: Dataset, projection: CausalProjection, *, assume_activity: bool = False) -> Graph`. Graph data is `summary_data(projection, "regulatory")` plus `claim_edges: int`, `assumption_links: int`; `notes` is extended with the three statements under "Graph data" in the spec. Link edge id `assume:<entity_id>`.

- [ ] **Step 1: Keep a baseline of the causal export**

Run: `uv run lcbkg project --kind causal --input tests/fixtures/synthetic_v0_1 --predicates tests/fixtures/synthetic_v0_1/predicates.jsonl --output temp/s3-02/before.graphml`
Expected: exit 0.

- [ ] **Step 2: Write the failing tests** in `tests/unit/project/test_regulatory.py`

```python
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
PREDS = str(FIXTURES / "predicates.jsonl")


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return load_dataset(FIXTURES)[0]


@pytest.fixture(scope="module")
def base(ds) -> CausalProjection:
    return project_causal(ds, PredicateRegistry.load(PREDS))


def _claim(base, aid, source, target, obj, subj=None):
    return dataclasses.replace(
        base.edges[0],
        assertion_id=aid,
        source=source,
        target=target,
        object_variable=obj,
        subject_variable=subj,
    )


def _build(ds, base, edges, *, assume=False, types=None):
    projection = dataclasses.replace(
        base, edges=tuple(edges), conflicts=(), contests=(), node_types=types or {}
    )
    return regulatory_graph(ds, projection, assume_activity=assume)


def _links(graph):
    return [(e.source, e.target) for e in graph.edges if e.data["kind"] == "assumption"]


def test_activity_and_amount_are_separate_nodes(ds, base) -> None:
    g = _build(
        ds,
        base,
        [
            _claim(base, "x:1", "x:a", "x:b", "activity"),
            _claim(base, "x:2", "x:c", "x:b", "abundance"),
        ],
    )
    assert {"x:b|activity", "x:b|abundance"} <= {n.id for n in g.nodes}


def _chain(base, variable):
    return [
        _claim(base, "x:1", "x:a", "x:b", variable),
        _claim(base, "x:2", "x:b", "x:c", "activity"),
    ]


def test_nothing_is_chained_by_default(ds, base) -> None:
    g = _build(ds, base, _chain(base, "activity"))
    assert _links(g) == []
    assert not [e for e in g.edges if e.source.endswith("|activity")]
    assert g.data["assumption_links"] == 0 and g.data["claim_edges"] == 2


def test_assumption_link_is_labelled_and_needs_both_nodes(ds, base) -> None:
    g = _build(ds, base, _chain(base, "activity"), assume=True)
    assert _links(g) == [("x:b|activity", "x:b|unspecified")]
    link = next(e for e in g.edges if e.data["kind"] == "assumption")
    assert link.id == "assume:x:b" and link.data["sign"] == 1
    assert link.data["assumption"] == "acts_through_activity"
    assert "assertion_id" not in link.data and "evidence_ids" not in link.data
    assert g.data["assumption_links"] == 1


@pytest.mark.parametrize("variable", ["abundance", "concentration", "process_rate", None])
def test_only_activity_is_linked(ds, base, variable) -> None:
    g = _build(ds, base, _chain(base, variable), assume=True)
    assert _links(g) == []


def test_protein_family_is_never_linked(ds, base) -> None:
    g = _build(
        ds, base, _chain(base, "activity"), assume=True, types={"x:b": EntityType.PROTEIN_FAMILY}
    )
    assert _links(g) == []


def test_stated_source_property_is_used_without_self_link(ds, base) -> None:
    g = _build(
        ds,
        base,
        [
            _claim(base, "x:1", "x:a", "x:b", "activity"),
            _claim(base, "x:2", "x:b", "x:c", "activity", "activity"),
        ],
        assume=True,
    )
    assert [e.source for e in g.edges if e.id == "x:2"] == ["x:b|activity"]
    assert _links(g) == []


def test_self_regulation_and_empty_projection(ds, base) -> None:
    g = _build(ds, base, [_claim(base, "x:1", "x:a", "x:a", "activity")], assume=True)
    assert _links(g) == [("x:a|activity", "x:a|unspecified")]
    empty = _build(ds, base, [], assume=True)
    assert empty.nodes == [] and empty.edges == []


def test_claim_edges_equal_the_causal_export(ds, base) -> None:
    g = regulatory_graph(ds, base)
    expected = {e.id: e.data for e in causal_graph(ds, base).edges}
    assert {e.id: {k: v for k, v in e.data.items() if k != "kind"} for e in g.edges} == expected
    assert all("disputed" in d and "evidence_ids" in d for d in expected.values())
    node = g.nodes[0]
    assert node.id == f"{node.data['entity_id']}|{node.data['variable']}"


def test_cli_is_deterministic_and_rejects_the_flag_elsewhere(tmp_path) -> None:
    common = ["--input", str(FIXTURES), "--predicates", PREDS]
    outs = [tmp_path / "1.graphml", tmp_path / "2.graphml"]
    for out in outs:
        args = ["project", "--kind", "regulatory", "--assume-activity", "--output", str(out)]
        assert main(args + common) == 0
    assert outs[0].read_bytes() == outs[1].read_bytes()
    bad = ["project", "--kind", "causal", "--assume-activity", "--output", str(tmp_path / "x")]
    assert main(bad + common) == 2
```

- [ ] **Step 3: Run them**

Run: `uv run pytest tests/unit/project/test_regulatory.py -q`
Expected: collection error, no module `lcbkg.project.regulatory`.

- [ ] **Step 4: Extract `edge_data` and `summary_data`, then implement `regulatory_graph`**
Links are computed from the set of node ids after all claim edges are added, in sorted entity order.

- [ ] **Step 5: Wire the CLI** in `commands.py`: add `regulatory` to `--kind`, add `--assume-activity`; it builds the same `ProjectionPolicy` as `causal` (and accepts `--permissive`); with another kind raise `QueryError("--assume-activity applies to --kind regulatory only")`; include `assume_activity` in the `policy` graph attribute for `regulatory` only.

- [ ] **Step 6: Verify**

Run: `uv run pytest tests/unit -q && uv run mypy src/lcbkg && uv run ruff check . && uv run ruff format --check .`
Expected: all pass. Repeat Step 1 into `temp/s3-02/after.graphml`; `cmp` reports no difference.

- [ ] **Step 7: Add to README "Graph export"** one example command and two sentences: nodes are per property; `--assume-activity` adds links that are assumptions, not evidence.

- [ ] **Step 8: Commit** on branch `feature/s3-02-regulatory-projection`: `feat(data): add regulatory projection export (S3-02)`, with the two plan files.

### Task 2: Release run

**Files:**
- Modify: `plan/S3-02-regulatory-projection.md` (append "Release run")

- [ ] **Step 1:** Export human (`--taxon NCBITaxon:9606`) with `causal`, `regulatory` and `regulatory --assume-activity` from `data/releases/lcbkg-2026.12.0` into `temp/s3-02/`, timing each.
Expected: exit 0 each; `claim_edges` in both regulatory files equals the causal edge count (16,409 last measured).
- [ ] **Step 2:** Load both regulatory files with NetworkX (`uv run --with networkx`). Expected: they load; with the flag, edge count = claim edges + links.
- [ ] **Step 3:** Append node, edge, link and time figures to the spec, and commit `docs: record S3-02 release run`.
