"""Signed causal projection with full accounting (AGENTS.md 8-9; ADR 0005).

Every assertion is either an included :class:`CausalEdge` or an :class:`Exclusion` with
explicit reasons. In strict mode an assertion is included only if all hold:

* its predicate is defined and in the ``causal`` family (association, physical,
  genetic, ... never enter: ``non_causal_predicate`` / ``undefined_predicate``);
* it is not a negated finding (``negated_finding``);
* its sign resolves: qualifier sign, else the predicate's intrinsic sign; disagreement
  is ``sign_conflict``, absence is ``unsigned`` (no sign is forced);
* its affected variable (``object_variable``) is known (``affected_variable_unknown``;
  permissive mode includes it with a flag) - the rule deferred in ADR 0003;
* its context matches the query (``unknown:*`` / ``incompatible:*``; with explicit
  hierarchy expansion also ``broader:*``, see :mod:`lcbkg.query.context`);
* its epistemic status is observed or imported_curated, unless inferred claims or
  hypotheses are explicitly included (``inferred_excluded`` / ``hypothesis_excluded``);
* subject and object satisfy the predicate's domain and range (``domain_violation`` /
  ``range_violation``);
* qualifiers agree with what the predicate implies (``directness_conflict`` /
  ``variable_conflict``). An unknown directness, or an unknown affected variable when the
  predicate admits exactly one, is taken from the predicate and flagged
  (``directness_from_predicate`` / ``object_variable_from_predicate``).

Disagreements are surfaced, never averaged:

* :class:`Conflict`: included edges with opposite signs for the same source and target
  whose affected variables are equal or unknown (unknown may hide a conflict) and whose
  contexts can coincide (:func:`~lcbkg.query.context.merge_contexts`: claims in two
  sibling compartments, or two species, do not conflict);
* :class:`Contest`: an included edge opposed by an *excluded* assertion in a compatible
  context (it matches the query and can share the edge's context; opposite-sign
  hypothesis/inferred claim, or a negated finding). The opposing
  claim must be about the same mechanism: compatible affected variable and compatible
  directness (a direct activation and an indirect inhibition can coexist), and a negated
  finding contests only an edge of its own sign, or any edge if it is unsigned.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field

from lcbkg.contracts import Assertion, Entity, ReactionEvent
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import Directness, EntityType, EpistemicStatus, PredicateFamily
from lcbkg.query.context import ContextMode, ContextQuery, match_context, merge_contexts
from lcbkg.query.hierarchy import ContextHierarchy
from lcbkg.validate.dataset import Dataset


@dataclass(frozen=True)
class ProjectionPolicy:
    """Options of a causal projection. Defaults are the strict policy."""

    context: ContextQuery = field(default_factory=ContextQuery)
    direct_only: bool = False
    include_inferred: bool = False
    include_hypotheses: bool = False


@dataclass(frozen=True)
class CausalEdge:
    """An included signed causal assertion with its provenance."""

    assertion_id: str
    source: str
    target: str
    predicate_id: str
    sign: int
    directness: str
    subject_variable: str | None
    object_variable: str | None
    epistemic_status: str
    context: dict[str, str]
    evidence_ids: tuple[str, ...]
    inference_rule_id: str | None
    inference_premise_ids: tuple[str, ...]
    flags: tuple[str, ...]


@dataclass(frozen=True)
class Exclusion:
    """An assertion left out of the projection, with all reasons."""

    assertion_id: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Conflict:
    """Included edges with opposite signs for the same source and target."""

    source: str
    target: str
    object_variables: tuple[str, ...]
    positive: tuple[str, ...]
    negative: tuple[str, ...]


@dataclass(frozen=True)
class Contest:
    """An included edge opposed by excluded assertions in a compatible context."""

    assertion_id: str
    opposite_sign_excluded: tuple[str, ...]
    negated_by: tuple[str, ...]


@dataclass(frozen=True)
class CausalProjection:
    """Result of a projection; ``edges`` + ``exclusions`` cover every assertion."""

    policy: ProjectionPolicy
    edges: tuple[CausalEdge, ...]
    exclusions: tuple[Exclusion, ...]
    conflicts: tuple[Conflict, ...]
    contests: tuple[Contest, ...]
    notes: tuple[str, ...]
    hierarchy: ContextHierarchy | None = field(default=None, repr=False, compare=False)
    #: Entity type of every loaded node (path search keeps families at path ends, ADR 0010).
    node_types: Mapping[str, EntityType] = field(default_factory=dict, repr=False, compare=False)

    def disputed_ids(self) -> frozenset[str]:
        """Assertion ids of included edges involved in a conflict or contest."""
        ids = {a for c in self.conflicts for a in (*c.positive, *c.negative)}
        ids |= {c.assertion_id for c in self.contests}
        return frozenset(ids)


@dataclass(frozen=True)
class _Assessment:
    assertion: Assertion
    reasons: tuple[str, ...]
    flags: tuple[str, ...]
    sign: int | None
    causal: bool
    context_ok: bool
    directness: Directness
    object_variable: str | None


def _node_types(dataset: Dataset) -> dict[str, EntityType]:
    types: dict[str, EntityType] = {}
    for record in dataset.of("entity"):
        assert isinstance(record, Entity)
        types[record.entity_id] = record.entity_type
    for event in dataset.of("reaction_event"):
        assert isinstance(event, ReactionEvent)
        types[event.event_id] = EntityType.REACTION
    return types


def _assess(
    a: Assertion,
    predicates: PredicateRegistry,
    policy: ProjectionPolicy,
    types: dict[str, EntityType],
    hierarchy: ContextHierarchy | None,
) -> _Assessment:
    reasons: list[str] = []
    flags: list[str] = []
    q = a.qualifiers
    definition = predicates.get(a.predicate_id)
    causal = definition is not None and definition.family is PredicateFamily.CAUSAL
    if definition is None:
        reasons.append("undefined_predicate")
    elif not causal:
        reasons.append("non_causal_predicate")
    else:
        if types.get(a.subject_id) not in definition.domain_types:
            reasons.append("domain_violation")
        if types.get(a.object_id) not in definition.range_types:
            reasons.append("range_violation")
    if q.negated:
        reasons.append("negated_finding")
    intrinsic = definition.causal_sign if definition else None
    sign = q.sign if q.sign is not None else intrinsic
    directness = q.directness
    object_variable = q.object_variable.value if q.object_variable else None
    if causal:  # sign and variable checks only make sense for causal predicates
        assert definition is not None
        if q.sign is not None and intrinsic is not None and q.sign != intrinsic:
            reasons.append("sign_conflict")
            sign = None
        elif sign is None and not q.negated:
            reasons.append("unsigned")
        implied = definition.implied_directness
        if implied is not None and directness is Directness.UNKNOWN:
            directness = implied
            flags.append("directness_from_predicate")
        elif implied is not None and directness is not implied:
            reasons.append("directness_conflict")
        allowed = definition.allowed_object_variables
        if q.object_variable is not None and allowed and q.object_variable not in allowed:
            reasons.append("variable_conflict")
        elif q.object_variable is None and len(allowed) == 1:
            object_variable = allowed[0].value
            flags.append("object_variable_from_predicate")
        if object_variable is None:
            if policy.context.mode is ContextMode.STRICT:
                reasons.append("affected_variable_unknown")
            else:
                flags.append("affected_variable_unknown")
    if policy.direct_only and directness is not Directness.DIRECT:
        reasons.append("not_direct")
    status = q.epistemic_status
    if status is EpistemicStatus.INFERRED:
        flags.append("inferred")
        if not policy.include_inferred:
            reasons.append("inferred_excluded")
    if status is EpistemicStatus.HYPOTHESIS:
        flags.append("hypothesis")
        if not policy.include_hypotheses:
            reasons.append("hypothesis_excluded")
    match = match_context(a.context, policy.context, hierarchy)
    reasons.extend(match.reasons)
    if match.matched:
        flags.extend(f"unknown_context:{f}" for f in match.unknown_fields)
        flags.extend(f"broader_context:{f}" for f in match.broader_fields)
    flags.extend(f"context_expanded:{f}" for f in match.expanded_fields)
    return _Assessment(
        a,
        tuple(sorted(set(reasons))),
        tuple(sorted(flags)),
        sign,
        causal,
        match.matched,
        directness,
        object_variable,
    )


def _edge(item: _Assessment) -> CausalEdge:
    a, q = item.assertion, item.assertion.qualifiers
    assert item.sign is not None
    return CausalEdge(
        assertion_id=a.assertion_id,
        source=a.subject_id,
        target=a.object_id,
        predicate_id=a.predicate_id,
        sign=item.sign,
        directness=item.directness.value,
        subject_variable=q.subject_variable.value if q.subject_variable else None,
        object_variable=item.object_variable,
        epistemic_status=q.epistemic_status.value,
        context=_context_dict(a),
        evidence_ids=tuple(sorted(a.evidence_ids)),
        inference_rule_id=a.inference.rule_id if a.inference else None,
        inference_premise_ids=tuple(sorted(a.inference.premise_ids)) if a.inference else (),
        flags=item.flags,
    )


def project_causal(
    dataset: Dataset,
    predicates: PredicateRegistry,
    policy: ProjectionPolicy | None = None,
    hierarchy: ContextHierarchy | None = None,
) -> CausalProjection:
    """Build the signed causal projection of a validated dataset.

    Raises:
        ValueError: if the policy expands context fields without a ``hierarchy``.
        HierarchyError: if an expanded query value is not a usable hierarchy term.
    """
    policy = policy or ProjectionPolicy()
    expand = policy.context.expand
    if expand and hierarchy is None:
        raise ValueError(f"expanding {list(expand)} requires a context hierarchy")
    if hierarchy is not None and not expand:
        raise ValueError("a context hierarchy is only used with ContextQuery.expand")
    for name in expand:
        assert hierarchy is not None
        hierarchy.check_query_term(name, getattr(policy.context, name))
    types = _node_types(dataset)
    assessed = [
        _assess(a, predicates, policy, types, hierarchy)
        for a in sorted(
            (a for a in dataset.of("assertion") if isinstance(a, Assertion)),
            key=lambda a: a.assertion_id,
        )
    ]
    included = [x for x in assessed if not x.reasons and x.sign is not None]
    excluded = [x for x in assessed if x.reasons or x.sign is None]
    edges = [_edge(x) for x in included]
    return CausalProjection(
        policy=policy,
        edges=tuple(edges),
        exclusions=tuple(Exclusion(x.assertion.assertion_id, x.reasons) for x in excluded),
        conflicts=_conflicts(edges, expand, hierarchy),
        contests=_contests(edges, excluded, expand, hierarchy),
        notes=(_context_note(policy.context), _CO_OCCURRENCE_NOTE),
        hierarchy=hierarchy,
        node_types=types,
    )


_CO_OCCURRENCE_NOTE = (
    "Edges existing in the same context do not establish co-occurrence in one cell."
)


def _context_note(query: ContextQuery) -> str:
    if not query.expand:
        return "Context values are compared exactly; ontology hierarchy expansion is not applied."
    broader = (
        "excluded (broader:<field>)"
        if query.mode is ContextMode.STRICT
        else "included with broader_context flags"
    )
    return (
        f"Context fields {', '.join(query.expand)} are expanded by ontology hierarchy: "
        "values that are the queried term or its is_a/part_of descendants match "
        f"(context_expanded flags); broader values are {broader}; other fields are compared "
        "exactly."
    )


def _variables_compatible(a: str | None, b: str | None) -> bool:
    return a is None or b is None or a == b


def _directness_compatible(a: str, b: Directness) -> bool:
    unknown = Directness.UNKNOWN.value
    return a == unknown or b is Directness.UNKNOWN or a == b.value


def _context_dict(a: Assertion) -> dict[str, str]:
    return {k: v for k, v in a.context.model_dump().items() if v is not None}


def _same_context(
    a: dict[str, str],
    b: dict[str, str],
    expand: tuple[str, ...],
    hierarchy: ContextHierarchy | None,
) -> bool:
    return merge_contexts(a, b, expand, hierarchy)[0] is not None


def _conflicts(
    edges: list[CausalEdge], expand: tuple[str, ...], hierarchy: ContextHierarchy | None
) -> tuple[Conflict, ...]:
    groups: dict[tuple[str, str], list[CausalEdge]] = defaultdict(list)
    for e in edges:
        groups[(e.source, e.target)].append(e)
    out = []
    for (source, target), group in sorted(groups.items()):
        pos: set[str] = set()
        neg: set[str] = set()
        for p in (e for e in group if e.sign > 0):
            for n in (e for e in group if e.sign < 0):
                if _variables_compatible(p.object_variable, n.object_variable) and _same_context(
                    p.context, n.context, expand, hierarchy
                ):
                    pos.add(p.assertion_id)
                    neg.add(n.assertion_id)
        if pos:
            involved = [e for e in group if e.assertion_id in pos | neg]
            variables = sorted({e.object_variable or "unknown" for e in involved})
            out.append(
                Conflict(source, target, tuple(variables), tuple(sorted(pos)), tuple(sorted(neg)))
            )
    return tuple(out)


def _contests(
    edges: list[CausalEdge],
    excluded: list[_Assessment],
    expand: tuple[str, ...],
    hierarchy: ContextHierarchy | None,
) -> tuple[Contest, ...]:
    # indexed by endpoints: a release has ~1e4 edges and ~1e5 exclusions
    by_pair: dict[tuple[str, str], list[_Assessment]] = defaultdict(list)
    for x in excluded:
        if x.context_ok:
            by_pair[(x.assertion.subject_id, x.assertion.object_id)].append(x)
    out = []
    for e in edges:
        opposite: list[str] = []
        negating: list[str] = []
        for x in by_pair.get((e.source, e.target), ()):
            a = x.assertion
            if not _variables_compatible(e.object_variable, x.object_variable):
                continue
            if not _directness_compatible(e.directness, x.directness):
                continue
            if not _same_context(e.context, _context_dict(a), expand, hierarchy):
                continue
            if a.qualifiers.negated and x.causal and x.sign in (None, e.sign):
                negating.append(a.assertion_id)
            elif not a.qualifiers.negated and x.causal and x.sign is not None and x.sign != e.sign:
                opposite.append(a.assertion_id)
        if opposite or negating:
            out.append(Contest(e.assertion_id, tuple(sorted(opposite)), tuple(sorted(negating))))
    return tuple(out)
