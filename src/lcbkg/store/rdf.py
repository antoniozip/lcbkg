"""Canonical records <-> RDF (ADR 0003: one node per record, qualifiers as properties).

Mapping (schema 0.1.0):

* Each top-level record is a node typed ``lcbkg:<ModelName>``. Its IRI is the expanded
  record identifier (for entities, the upstream term IRI itself).
* Each field is a property ``lcbkg:<field_name>``; nested models are blank nodes typed
  ``lcbkg:<ModelName>``; tuple fields are repeated properties (order not semantic).
* CURIE values become IRIs via the prefix registry; enum values become
  ``lcbkg-vocab:<Enum>.<value>`` IRIs; other values become typed literals.
* An assertion node does **not** emit a direct ``subject predicate object`` triple: that
  would drop its context and qualifiers.
* Source manifests are build metadata and are not converted.
* Nested blank nodes get deterministic labels (parent, field, canonical content).
* The persisted serialization is N-Triples (:func:`serialize`). rdflib's Turtle writer
  rounds ``xsd:double`` values to 7 significant digits, so Turtle is lossy for floats
  and must not be used as a stored representation.
* Import is strict: unknown properties, untyped or foreign subjects, record types on
  blank nodes and unregistered or invalid CURIEs raise :class:`RdfConversionError`.

The namespaces are provisional URNs; no resolvable IRIs have been registered.
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
from typing import Any

from pydantic import BaseModel
from rdflib import RDF, XSD, BNode, Graph, Literal, Namespace, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.term import Node

from lcbkg.contracts import RECORD_TYPES
from lcbkg.contracts.canonical import canonical_json
from lcbkg.contracts.introspect import (
    ID_FIELDS,
    curie_fields,
    enum_in,
    is_tuple_field,
    models_in,
)
from lcbkg.validate.dataset import Dataset, LoadedRecord
from lcbkg.validate.prefixes import PrefixRegistry

LCBKG = Namespace("urn:lcbkg:schema:0.1:")
VOCAB = Namespace("urn:lcbkg:vocab:0.1:")

#: Record types converted to RDF (manifests excluded).
RDF_RECORD_TYPES: dict[str, type[BaseModel]] = {
    k: v for k, v in RECORD_TYPES.items() if k in ID_FIELDS
}


class RdfConversionError(ValueError):
    """Raised when a graph cannot be mapped back to valid canonical records."""


def class_iri(model: type[BaseModel]) -> URIRef:
    """RDF class of a model."""
    return LCBKG[model.__name__]


def prop_iri(field_name: str) -> URIRef:
    """RDF property of a field."""
    return LCBKG[field_name]


def enum_iri(member: enum.Enum) -> URIRef:
    """IRI of an enumeration value."""
    return VOCAB[f"{type(member).__name__}.{member.value}"]


def _literal(value: Any) -> Literal:
    if isinstance(value, bool):
        return Literal(value, datatype=XSD.boolean)
    if isinstance(value, int):
        return Literal(value, datatype=XSD.integer)
    if isinstance(value, float):
        return Literal(value, datatype=XSD.double)
    if isinstance(value, dt.datetime):
        return Literal(value, datatype=XSD.dateTime)
    if isinstance(value, dt.date):
        return Literal(value, datatype=XSD.date)
    if isinstance(value, str):
        return Literal(value, datatype=XSD.string)
    raise TypeError(f"unsupported literal type: {type(value).__name__}")


def _nested_bnode(parent: Node, field_name: str, item: BaseModel) -> BNode:
    """Deterministic blank node for a nested model: parent + field + canonical content.

    Contracts forbid duplicate list items, so labels are unique within a parent field;
    identical inputs therefore always yield identical labels (no canonicalization pass).
    """
    content = canonical_json(item.model_dump(mode="json"))
    digest = hashlib.sha256(f"{parent}|{field_name}|{content}".encode()).hexdigest()
    return BNode(f"b{digest[:32]}")


def _add_fields(
    graph: Graph, node: Node, record: BaseModel, registry: PrefixRegistry, skip: str | None
) -> None:
    model = type(record)
    graph.add((node, RDF.type, class_iri(model)))
    curies = curie_fields(model)
    for name in model.model_fields:
        if name == skip:
            continue
        value = getattr(record, name)
        values = value if isinstance(value, tuple) else (value,)
        for item in values:
            if item is None:
                continue
            obj: Node
            if isinstance(item, BaseModel):
                obj = _nested_bnode(node, name, item)
                _add_fields(graph, obj, item, registry, None)
            elif isinstance(item, enum.Enum):
                obj = enum_iri(item)
            elif name in curies:
                obj = URIRef(registry.expand(item))
            else:
                obj = _literal(item)
            graph.add((node, prop_iri(name), obj))


def to_graph(dataset: Dataset, registry: PrefixRegistry) -> Graph:
    """Convert all non-manifest records of a dataset into one RDF graph."""
    graph = Graph()
    graph.bind("lcbkg", LCBKG)
    graph.bind("lcbkgv", VOCAB)
    for rtype in RDF_RECORD_TYPES:
        id_field = ID_FIELDS[rtype]
        for item in dataset.records[rtype]:
            node = URIRef(registry.expand(getattr(item.record, id_field)))
            _add_fields(graph, node, item.record, registry, id_field)
    return graph


def _python_value(
    obj: Node,
    model: type[BaseModel],
    name: str,
    graph: Graph,
    registry: PrefixRegistry,
    visited: set[Node] | None = None,
) -> Any:
    annotation = model.model_fields[name].annotation
    if isinstance(obj, BNode):
        nested = models_in(annotation)
        if len(nested) != 1:
            raise RdfConversionError(f"{model.__name__}.{name}: unexpected blank node")
        return _read_node(graph, obj, nested[0], registry, None, visited)
    if isinstance(obj, URIRef):
        enum_cls = enum_in(annotation)
        if enum_cls is not None:
            prefix = str(VOCAB[f"{enum_cls.__name__}."])
            if not str(obj).startswith(prefix):
                raise RdfConversionError(f"{model.__name__}.{name}: {obj} is not a {prefix}*")
            return str(obj)[len(prefix) :]
        if name in curie_fields(model):
            return _contract(str(obj), registry)
        raise RdfConversionError(f"{model.__name__}.{name}: unexpected IRI {obj}")
    if isinstance(obj, Literal):
        return obj.toPython()
    raise RdfConversionError(f"{model.__name__}.{name}: unsupported node {obj!r}")


def _contract(iri: str, registry: PrefixRegistry) -> str:
    try:
        curie = registry.contract(iri)
    except KeyError as exc:
        raise RdfConversionError(f"no registered namespace for {iri}") from exc
    issue = registry.check(curie)
    if issue is not None:
        raise RdfConversionError(f"{iri} -> {curie}: {issue.code}: {issue.message}")
    return curie


def _read_node(
    graph: Graph,
    node: Node,
    model: type[BaseModel],
    registry: PrefixRegistry,
    id_field: str | None,
    visited: set[Node] | None = None,
) -> dict[str, Any]:
    if visited is not None:
        visited.add(node)
    data: dict[str, Any] = {}
    allowed = {prop_iri(n) for n in model.model_fields} | {RDF.type}
    unknown = {p for p in graph.predicates(node, None) if p not in allowed}
    if unknown:
        raise RdfConversionError(
            f"{model.__name__}: unknown properties {sorted(map(str, unknown))}"
        )
    for name in model.model_fields:
        if name == id_field:
            data[name] = _contract(str(node), registry)
            continue
        objs = sorted(graph.objects(node, prop_iri(name)), key=lambda o: o.n3())
        values = [_python_value(o, model, name, graph, registry, visited) for o in objs]
        if is_tuple_field(model, name):
            if values:
                data[name] = values
        elif len(values) > 1:
            raise RdfConversionError(f"{model.__name__}.{name}: {len(values)} values")
        elif values:
            data[name] = values[0]
    return data


def from_graph(graph: Graph, registry: PrefixRegistry) -> Dataset:
    """Rebuild canonical records from a graph produced by :func:`to_graph`.

    Raises:
        RdfConversionError: on unknown properties, multi-valued scalars or invalid records.
    """
    dataset = Dataset()
    visited: set[Node] = set()
    for rtype, model in RDF_RECORD_TYPES.items():
        nodes = sorted(graph.subjects(RDF.type, class_iri(model)), key=str)
        for node in nodes:
            if not isinstance(node, URIRef):
                raise RdfConversionError(f"{model.__name__} record on a blank node: {node}")
            data = _read_node(graph, node, model, registry, ID_FIELDS[rtype], visited)
            try:
                record = model.model_validate(data)
            except ValueError as exc:
                raise RdfConversionError(f"{node}: {exc}") from exc
            dataset.records[rtype].append(LoadedRecord(rtype, record, f"rdf:{node}"))
    leftover = {s for s in graph.subjects() if s not in visited}
    if leftover:
        sample = sorted(str(s) for s in leftover)[:5]
        raise RdfConversionError(f"{len(leftover)} subjects not part of any record: {sample}")
    return dataset


def serialize(graph: Graph, *, canonicalize: bool = False) -> str:
    """Serialize to N-Triples (sorted lines), the lossless persisted form.

    Graphs from :func:`to_graph` already carry deterministic blank-node labels, so plain
    sorting gives byte-identical output for identical inputs. ``canonicalize=True``
    additionally relabels blank nodes by RDF graph canonicalization, for graphs from other
    sources (e.g. re-parsed text, whose labels rdflib renames); it is slow on large graphs.
    """
    source = to_canonical_graph(graph) if canonicalize else graph
    text = source.serialize(format="nt")
    return "".join(sorted(line + "\n" for line in text.splitlines() if line.strip()))


def parse(text: str) -> Graph:
    """Parse N-Triples produced by :func:`serialize`."""
    return Graph().parse(data=text, format="nt")
