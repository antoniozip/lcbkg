"""SIGNOR ``EFFECT`` x ``DIRECT`` mapping spec (``ontologies/mappings/signor_effects.toml``).

The spec names project predicates by label; :func:`load_effect_map` resolves them against
the predicate registry and checks every entry before any row is mapped (all problems are
reported together). See the spec file header for the semantics (ADR 0009).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from lcbkg.contracts.base import CanonicalModel, NonEmptyStr
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import Directness, EntityType, VariableKind

DIRECTNESS = {"t": Directness.DIRECT, "f": Directness.UNKNOWN, "": Directness.UNKNOWN}
QUANTITY = "quantity"


class EffectSpec(CanonicalModel):
    """One ``[[effect]]`` entry."""

    effect: NonEmptyStr
    sign: Literal[-1, 1] | None = None
    object_variable: Literal["activity", "quantity"] | None = None
    direct_relation: NonEmptyStr
    directness_if_t: Literal["direct", "unknown"] = "direct"
    other_relation: NonEmptyStr | None = None
    note: str | None = None


class SpecHeader(CanonicalModel):
    """``[spec]`` table."""

    version: NonEmptyStr
    source: NonEmptyStr


class MappingGapError(LookupError):
    """A row the spec cannot map; ``code`` is the quarantine reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EffectMapError(ValueError):
    """The spec is malformed or inconsistent with the registry; ``problems`` lists all."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class MappedEffect:
    """Predicate and qualifiers for one row."""

    predicate_id: str
    sign: Literal[-1, 1] | None
    directness: Directness
    object_variable: VariableKind | None


@dataclass(frozen=True)
class EffectMap:
    """Resolved mapping: ``(effect, direct?)`` -> predicate id plus the entry."""

    version: str
    entries: dict[str, EffectSpec]
    predicates: dict[tuple[str, bool], str]

    def lookup(self, effect: str, direct: str, object_type: EntityType) -> MappedEffect:
        """Map one row's ``EFFECT``/``DIRECT``.

        Raises:
            MappingGapError: ``effect_not_mapped``, ``invalid_direct_value`` or
                ``no_faithful_predicate`` (no relation for a non-direct row).
        """
        entry = self.entries.get(effect)
        if entry is None:
            raise MappingGapError("effect_not_mapped")
        if direct not in DIRECTNESS:
            raise MappingGapError("invalid_direct_value")
        stated_direct = DIRECTNESS[direct] is Directness.DIRECT
        if (effect, stated_direct) not in self.predicates:
            raise MappingGapError("no_faithful_predicate")
        directness = Directness(entry.directness_if_t) if stated_direct else Directness.UNKNOWN
        variable: VariableKind | None = None
        if entry.object_variable == "activity":
            variable = VariableKind.ACTIVITY
        elif entry.object_variable == QUANTITY:
            chemical = object_type is EntityType.CHEMICAL_ENTITY
            variable = VariableKind.CONCENTRATION if chemical else VariableKind.ABUNDANCE
        predicate = self.predicates[(effect, stated_direct)]
        return MappedEffect(predicate, entry.sign, directness, variable)


def _resolve(registry: PredicateRegistry, label: str, problems: list[str]) -> str | None:
    found = [d for d in registry if d.label == label]
    if len(found) != 1:
        problems.append(f"relation label {label!r} matches {len(found)} registry predicates")
        return None
    return found[0].predicate_id


def _check(entry: EffectSpec, registry: PredicateRegistry, pid: str, problems: list[str]) -> None:
    definition = registry.get(pid)
    assert definition is not None
    implied = definition.implied_directness
    if implied is Directness.DIRECT and entry.directness_if_t != "direct":
        problems.append(f"{entry.effect!r}: {definition.label!r} implies direct")
    if definition.causal_sign is not None and definition.causal_sign != entry.sign:
        problems.append(f"{entry.effect!r}: {definition.label!r} has sign {definition.causal_sign}")
    allowed = set(definition.allowed_object_variables)
    needed = {
        "activity": {VariableKind.ACTIVITY},
        QUANTITY: {VariableKind.ABUNDANCE, VariableKind.CONCENTRATION},
        None: set(),
    }[entry.object_variable]
    if allowed and not needed <= allowed:
        problems.append(f"{entry.effect!r}: {definition.label!r} does not admit {sorted(needed)}")


def load_effect_map(path: Path, registry: PredicateRegistry) -> EffectMap:
    """Load and resolve the spec.

    Raises:
        EffectMapError: listing every problem (syntax, duplicates, unresolved labels, sign
            or variable conflicts with the registry).
    """
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    problems: list[str] = []
    extra = sorted(set(data) - {"spec", "effect"})
    if extra:
        problems.append(f"unknown tables {extra}")
    try:
        header = SpecHeader.model_validate(data.get("spec", {}))
        entries = [EffectSpec.model_validate(item) for item in data.get("effect", [])]
    except ValidationError as exc:
        raise EffectMapError([str(exc)]) from exc
    by_effect: dict[str, EffectSpec] = {}
    predicates: dict[tuple[str, bool], str] = {}
    for entry in entries:
        if entry.effect in by_effect:
            problems.append(f"duplicate effect {entry.effect!r}")
        by_effect[entry.effect] = entry
        for direct, label in ((True, entry.direct_relation), (False, entry.other_relation)):
            if label is None:
                continue
            pid = _resolve(registry, label, problems)
            if pid is not None:
                predicates[(entry.effect, direct)] = pid
                _check(entry, registry, pid, problems)
    if not entries:
        problems.append("spec defines no effects")
    if problems:
        raise EffectMapError(problems)
    return EffectMap(header.version, by_effect, predicates)
