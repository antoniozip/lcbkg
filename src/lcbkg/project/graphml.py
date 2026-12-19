"""Minimal deterministic GraphML writer (standard library only; S3-01).

Attribute values are str, int, float or bool; ``None`` is omitted (unknown is not written),
and sequences are joined with a space (identifiers contain none).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape, quoteattr

_ILLEGAL = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


@dataclass(frozen=True)
class Node:
    id: str
    data: dict[str, Any]


@dataclass(frozen=True)
class Edge:
    id: str
    source: str
    target: str
    data: dict[str, Any]


def _clean(data: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, value in data.items():
        if isinstance(value, list | tuple):
            value = " ".join(str(v) for v in value) or None
        if value is not None:
            out[name] = value
    return out


@dataclass
class Graph:
    """A directed multigraph with typed attributes."""

    data: dict[str, Any] = field(default_factory=dict)
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)

    def node(self, node_id: str, /, **data: Any) -> None:
        self.nodes.append(Node(node_id, _clean(data)))

    def edge(self, edge_id: str, source: str, target: str, /, **data: Any) -> None:
        self.edges.append(Edge(edge_id, source, target, _clean(data)))


def _type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "long"
    return "double" if isinstance(value, float) else "string"


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return escape(_ILLEGAL.sub("", str(value)))


def _attr(value: str) -> str:
    return quoteattr(_ILLEGAL.sub("", value))


def render_graphml(graph: Graph) -> str:
    """GraphML text with sorted keys, nodes and edges."""
    keys: dict[tuple[str, str], str] = {}
    items: list[tuple[str, Mapping[str, Any]]] = [("graph", _clean(graph.data))]
    items += [("node", n.data) for n in graph.nodes]
    items += [("edge", e.data) for e in graph.edges]
    for scope, data in items:
        for name, value in data.items():
            kind = _type(value)
            if keys.setdefault((scope, name), kind) != kind:
                keys[(scope, name)] = "string"
    ids = {key: f"k{i}" for i, key in enumerate(sorted(keys))}

    def fields(scope: str, data: Mapping[str, Any]) -> str:
        return "".join(
            f'<data key="{ids[(scope, n)]}">{_text(v)}</data>' for n, v in sorted(data.items())
        )

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
    ]
    lines += [
        f'<key id="{ids[k]}" for="{k[0]}" attr.name={_attr(k[1])} attr.type="{keys[k]}"/>'
        for k in sorted(keys)
    ]
    lines.append('<graph id="G" edgedefault="directed">')
    lines.append(fields("graph", items[0][1]))
    lines += [
        f"<node id={_attr(n.id)}>{fields('node', n.data)}</node>"
        for n in sorted(graph.nodes, key=lambda n: n.id)
    ]
    lines += [
        f"<edge id={_attr(e.id)} source={_attr(e.source)} target={_attr(e.target)}>"
        f"{fields('edge', e.data)}</edge>"
        for e in sorted(graph.edges, key=lambda e: e.id)
    ]
    lines += ["</graph>", "</graphml>"]
    return "\n".join(lines) + "\n"
