"""Project predicate registry resolved by label against a pinned relation ontology.

The curated spec (``ontologies/predicates/lcbkg_predicates.spec.toml``) names each
predicate by its exact source label and adds the project semantics the source does not
provide: family, intrinsic sign, implied directness/affected variable, entity-type
domain/range, scope notes and examples. Identifiers, labels, definitions and logical
characteristics are copied from the pinned ontology, so no relation identifier is ever
written by hand (ADR 0008). ``require_ancestor_labels`` cross-checks the curation against
the ontology's own ``is_a`` hierarchy where the ontology encodes it (e.g. "positively
regulates" must descend from "causally upstream of, positive effect"). Where it does not
(RO 2026-09-04 gives the direct/indirect activity/quantity relations no signed ancestor),
the curated sign rests on the source definition text and the spec's review status.

Resolution fails as a whole, listing every problem, if any label is unknown, obsolete or
ambiguous, an identifier's prefix is not registered, a required ancestor is missing, or
the source relation has no definition.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from lcbkg.contracts.base import SCHEMA_VERSION, CanonicalModel, NonEmptyStr
from lcbkg.contracts.canonical import canonical_dict, canonical_json
from lcbkg.contracts.manifest import SourceManifest
from lcbkg.contracts.predicate import PredicateDefinition
from lcbkg.contracts.vocab import (
    Directness,
    EntityType,
    PredicateFamily,
    ReviewStatus,
    VariableKind,
)
from lcbkg.sources.ro import RelationCatalog, ResolutionError
from lcbkg.validate.prefixes import PrefixRegistry

RESOLVER_VERSION = "predicate-resolver/0.1.0"
REGISTRY_FILE = "lcbkg_predicates.jsonl"
MANIFEST_FILE = "manifest.jsonl"


class PredicateSpec(CanonicalModel):
    """Curated project semantics for one source relation, referenced by label."""

    relation_label: NonEmptyStr = Field(description="Exact label in the pinned ontology.")
    family: PredicateFamily
    causal_sign: Literal[-1, 1] | None = None
    implied_directness: Directness | None = None
    allowed_object_variables: tuple[VariableKind, ...] = ()
    domain_types: tuple[EntityType, ...] = Field(min_length=1)
    range_types: tuple[EntityType, ...] = Field(min_length=1)
    require_ancestor_labels: tuple[NonEmptyStr, ...] = ()
    scope_note: NonEmptyStr | None = None
    examples: tuple[str, ...] = ()
    counterexamples: tuple[str, ...] = ()
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED


class SpecHeader(CanonicalModel):
    """``[spec]`` table: which pinned source the labels refer to."""

    version: NonEmptyStr
    source_config: NonEmptyStr = Field(
        description="Source TOML path, relative to the spec file's directory."
    )


@dataclass(frozen=True)
class PredicateSpecFile:
    """A loaded spec file."""

    header: SpecHeader
    predicates: tuple[PredicateSpec, ...]


class SpecError(ValueError):
    """The spec file is malformed or cannot be resolved; ``problems`` lists every issue."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def load_spec(path: Path) -> PredicateSpecFile:
    """Load and validate a predicate spec TOML file.

    Raises:
        SpecError: on unknown keys, invalid values or duplicate labels.
    """
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    problems: list[str] = []
    extra = sorted(set(data) - {"spec", "predicate"})
    if extra:
        problems.append(f"unknown top-level keys: {extra}")
    try:
        header = SpecHeader.model_validate(data.get("spec", {}))
    except ValidationError as exc:
        raise SpecError([f"[spec]: {exc}"]) from exc
    specs: list[PredicateSpec] = []
    for index, item in enumerate(data.get("predicate", [])):
        try:
            specs.append(PredicateSpec.model_validate(item))
        except ValidationError as exc:
            problems.append(f"predicate #{index + 1}: {exc}")
    seen: set[str] = set()
    for spec in specs:
        if spec.relation_label in seen:
            problems.append(f"duplicate relation_label {spec.relation_label!r}")
        seen.add(spec.relation_label)
    if not specs and not problems:
        problems.append("spec defines no predicates")
    if problems:
        raise SpecError(problems)
    return PredicateSpecFile(header, tuple(specs))


def _resolve_one(
    spec: PredicateSpec, catalog: RelationCatalog, registry: PrefixRegistry
) -> PredicateDefinition:
    term = catalog.by_label(spec.relation_label)
    issue = registry.check(term.relation_id)
    if issue is not None:
        raise ResolutionError("unregistered_prefix", f"{term.relation_id}: {issue}")
    if term.definition is None:
        raise ResolutionError("missing_definition", f"{term.relation_id} has no definition")
    ancestors = catalog.ancestors(term.relation_id)
    for label in spec.require_ancestor_labels:
        required = catalog.by_label(label)
        if required.relation_id not in ancestors:
            raise ResolutionError(
                "ancestor_mismatch",
                f"{term.relation_id} ({term.label!r}) does not descend from "
                f"{required.relation_id} ({label!r})",
            )
    return PredicateDefinition(
        schema_version=SCHEMA_VERSION,
        predicate_id=term.relation_id,
        label=term.label,
        definition=term.definition,
        definition_source=term.source,
        family=spec.family,
        causal_sign=spec.causal_sign,
        implied_directness=spec.implied_directness,
        allowed_object_variables=spec.allowed_object_variables,
        domain_types=spec.domain_types,
        range_types=spec.range_types,
        symmetric=term.symmetric,
        transitive=term.transitive,
        scope_note=spec.scope_note,
        examples=spec.examples,
        counterexamples=spec.counterexamples,
        review_status=spec.review_status,
    )


def resolve_predicates(
    spec: PredicateSpecFile, catalog: RelationCatalog, registry: PrefixRegistry
) -> list[PredicateDefinition]:
    """Resolve every spec entry; fail with all problems if any entry does not resolve.

    Raises:
        SpecError: listing ``label: reason_code: message`` for each failing entry.
    """
    out: list[PredicateDefinition] = []
    problems: list[str] = []
    for item in spec.predicates:
        try:
            out.append(_resolve_one(item, catalog, registry))
        except ResolutionError as exc:
            problems.append(f"{item.relation_label!r}: {exc.code}: {exc}")
        except ValidationError as exc:
            problems.append(f"{item.relation_label!r}: invalid_definition: {exc}")
    ids = [d.predicate_id for d in out]
    problems += [
        f"{i}: several spec entries resolve to it" for i in sorted(set(ids)) if ids.count(i) > 1
    ]
    if problems:
        raise SpecError(problems)
    return sorted(out, key=lambda d: d.predicate_id)


def render_registry(
    definitions: list[PredicateDefinition], manifest: SourceManifest
) -> dict[str, str]:
    """Canonical file contents of the resolved registry and its source provenance.

    The provenance line is the snapshot's ``SourceManifest`` without
    ``retrieval_timestamp``: the registry depends only on the pinned bytes, so a re-fetch
    of the same release elsewhere must not make the committed files stale.
    """
    ordered = sorted(definitions, key=lambda d: d.predicate_id)
    lines = [canonical_json(canonical_dict(d)) for d in ordered]
    provenance = {k: v for k, v in canonical_dict(manifest).items() if k != "retrieval_timestamp"}
    return {
        REGISTRY_FILE: "".join(line + "\n" for line in lines),
        MANIFEST_FILE: canonical_json(provenance) + "\n",
    }
