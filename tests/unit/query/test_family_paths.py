"""Protein families in path search (S2-02e, ADR 0010 decision 6).

A strict path may start or end at a family but never pass through one: two claims on the
same family may concern different members. Permissive mode keeps such paths, flagged and
unsigned.
"""

from __future__ import annotations

import pytest

from lcbkg.contracts.vocab import EntityType
from lcbkg.project.causal import CausalEdge, CausalProjection, ProjectionPolicy
from lcbkg.query.context import ContextMode, ContextQuery
from lcbkg.query.paths import FAMILY_INTERMEDIATE_CAVEAT, FAMILY_NODE_CAVEAT, find_paths

X, F, Y = "example:x", "example:family", "example:y"
TYPES = {X: EntityType.PROTEIN, F: EntityType.PROTEIN_FAMILY, Y: EntityType.PROTEIN}


def _edge(aid: str, source: str, target: str, sign: int) -> CausalEdge:
    return CausalEdge(
        assertion_id=aid,
        source=source,
        target=target,
        predicate_id="RO:0002450",
        sign=sign,
        directness="direct",
        subject_variable="activity",
        object_variable="activity",
        epistemic_status="imported_curated",
        context={"taxon_id": "NCBITaxon:9606"},
        evidence_ids=(f"example:e-{aid}",),
        inference_rule_id=None,
        inference_premise_ids=(),
        flags=(),
    )


def _projection(mode: ContextMode) -> CausalProjection:
    return CausalProjection(
        policy=ProjectionPolicy(context=ContextQuery(mode=mode)),
        edges=(_edge("example:xf", X, F, 1), _edge("example:fy", F, Y, -1)),
        exclusions=(),
        conflicts=(),
        contests=(),
        notes=(),
        node_types=TYPES,
    )


@pytest.mark.scientific
def test_strict_never_passes_through_family() -> None:
    result = find_paths(_projection(ContextMode.STRICT), X, Y, max_length=3)
    assert result.paths == ()
    assert result.pruned_family_intermediate == 1


@pytest.mark.scientific
@pytest.mark.parametrize(("source", "target"), [(X, F), (F, Y)])
def test_strict_family_endpoint_kept_with_caveat(source: str, target: str) -> None:
    result = find_paths(_projection(ContextMode.STRICT), source, target, max_length=1)
    (path,) = result.paths
    assert FAMILY_NODE_CAVEAT in path.caveats
    assert path.flags == ()
    assert path.composed_sign == path.edges[0].sign  # a one-edge path keeps its sign
    assert result.pruned_family_intermediate == 0


@pytest.mark.scientific
def test_permissive_through_family_flagged_and_unsigned() -> None:
    result = find_paths(_projection(ContextMode.PERMISSIVE), X, Y, max_length=3)
    (path,) = result.paths
    assert path.nodes == (X, F, Y)
    assert path.flags == ("family_intermediate",)
    assert path.composed_sign is None  # would otherwise be -1
    assert FAMILY_INTERMEDIATE_CAVEAT in path.caveats
    assert result.pruned_family_intermediate == 0


def test_paths_without_families_are_unchanged() -> None:
    projection = CausalProjection(
        policy=ProjectionPolicy(),
        edges=(_edge("example:xy", X, Y, 1),),
        exclusions=(),
        conflicts=(),
        contests=(),
        notes=(),
        node_types=TYPES,
    )
    (path,) = find_paths(projection, X, Y).paths
    assert path.flags == () and path.composed_sign == 1
    assert FAMILY_NODE_CAVEAT not in path.caveats


@pytest.mark.scientific
def test_last_hop_into_a_family_is_not_counted_as_pruned() -> None:
    """Only steps that could have become intermediates count (review finding I2)."""
    result = find_paths(_projection(ContextMode.STRICT), X, Y, max_length=1)
    assert result.paths == ()
    assert result.pruned_family_intermediate == 0  # X -> F ends the search anyway
    longer = find_paths(_projection(ContextMode.STRICT), X, Y, max_length=2)
    assert longer.pruned_family_intermediate == 1  # X -> F -> Y would pass through F
