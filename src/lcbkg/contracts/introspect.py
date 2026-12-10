"""Field-level introspection of contract models (used by validation, RDF and SHACL)."""

from __future__ import annotations

import enum
import functools
import inspect
from collections.abc import Iterator
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

from lcbkg.contracts.base import CURIE_PATTERN

#: Identifier field of each top-level record type.
ID_FIELDS: dict[str, str] = {
    "entity": "entity_id",
    "assertion": "assertion_id",
    "evidence": "evidence_id",
    "reaction_event": "event_id",
    "mapping": "mapping_id",
    "model_assumption": "assumption_id",
    "ontology_relation": "ontology_relation_id",
}


def models_in(annotation: Any) -> list[type[BaseModel]]:
    """Model classes appearing anywhere in a type annotation."""
    if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in get_args(annotation) for m in models_in(arg)]


def enum_in(annotation: Any) -> type[enum.Enum] | None:
    """The Enum class in an annotation, if any."""
    if inspect.isclass(annotation) and issubclass(annotation, enum.Enum):
        return annotation
    for arg in get_args(annotation):
        found = enum_in(arg)
        if found is not None:
            return found
    return None


def literal_values(annotation: Any) -> tuple[Any, ...] | None:
    """Allowed values of a ``Literal[...]`` annotation (possibly inside Optional)."""
    if get_origin(annotation) is Literal:
        return get_args(annotation)
    for arg in get_args(annotation):
        found = literal_values(arg)
        if found is not None:
            return found
    return None


def is_tuple_field(model: type[BaseModel], name: str) -> bool:
    """True for ``tuple[X, ...]`` fields (multi-valued, order not semantic)."""
    return get_origin(model.model_fields[name].annotation) is tuple


def _schema_has_curie(prop: dict[str, Any]) -> bool:
    if prop.get("pattern") == CURIE_PATTERN:
        return True
    nested = list(prop.get("anyOf", []))
    if "items" in prop:
        nested.append(prop["items"])
    return any(isinstance(p, dict) and _schema_has_curie(p) for p in nested)


@functools.cache
def curie_fields(model: type[BaseModel]) -> frozenset[str]:
    """Names of fields of ``model`` typed as CURIE (scalar, optional or tuple)."""
    props = model.model_json_schema(mode="validation")["properties"]
    return frozenset(name for name, prop in props.items() if _schema_has_curie(prop))


def iter_curies(record: BaseModel, path: str = "") -> Iterator[tuple[str, str]]:
    """Yield ``(field_path, curie)`` for every CURIE value in a record, recursively."""
    model = type(record)
    for name in model.model_fields:
        value = getattr(record, name)
        where = f"{path}{name}"
        items = value if isinstance(value, tuple) else (value,)
        for index, item in enumerate(items):
            item_path = f"{where}[{index}]" if isinstance(value, tuple) else where
            if isinstance(item, BaseModel):
                yield from iter_curies(item, f"{item_path}.")
            elif isinstance(item, str) and name in curie_fields(model):
                yield item_path, item
