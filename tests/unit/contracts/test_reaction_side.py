"""Relative membrane side on reaction participants and schema 0.2.0 read compatibility (S2-03a).

Synthetic records only (``example`` prefix).
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from lcbkg.contracts import ReactionEvent
from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.store.rdf import from_graph, to_graph
from lcbkg.validate.dataset import Dataset, LoadedRecord
from lcbkg.validate.prefixes import PrefixRegistry


def _transport(version: str, participants: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": version,
        "event_id": "example:transport-1",
        "event_type": "transport",
        "participants": participants,
        "epistemic_status": "hypothesis",
    }


def test_current_schema_version_is_0_2_0() -> None:
    assert SCHEMA_VERSION == "0.2.0"


def test_same_compound_both_sides_and_locations_is_not_duplicate() -> None:
    event = ReactionEvent.model_validate(
        _transport(
            "0.2.0",
            [
                {"entity_id": "example:na", "role": "reactant", "location_side": "out"},
                {"entity_id": "example:na", "role": "reactant", "location_side": "in"},
                {"entity_id": "example:na", "role": "product", "location_side": "in"},
            ],
        )
    )
    assert [p.location_side for p in event.participants] == ["out", "in", "in"]
    assert all(p.compartment_id is None for p in event.participants)


def test_same_side_twice_is_still_duplicate() -> None:
    one = {"entity_id": "example:na", "role": "reactant", "location_side": "out"}
    two = one | {"stoichiometry": 2}  # not identical items, same participant key
    with pytest.raises(ValidationError, match="duplicate_participant"):
        ReactionEvent.model_validate(_transport("0.2.0", [one, two]))


def test_unknown_side_value_rejected() -> None:
    bad = {"entity_id": "example:na", "role": "reactant", "location_side": "cytosol"}
    with pytest.raises(ValidationError):
        ReactionEvent.model_validate(_transport("0.2.0", [bad]))


def test_v010_event_with_side_is_rejected() -> None:
    side = {"entity_id": "example:na", "role": "reactant", "location_side": "in"}
    with pytest.raises(ValidationError, match="field_not_in_schema_version"):
        ReactionEvent.model_validate(_transport("0.1.0", [side]))


def test_v010_event_without_side_still_valid(reaction_data: dict[str, Any]) -> None:
    reaction_data["schema_version"] = "0.1.0"
    assert ReactionEvent.model_validate(reaction_data).schema_version == "0.1.0"


def test_side_round_trips_through_rdf() -> None:
    event = ReactionEvent.model_validate(
        _transport(
            "0.2.0",
            [
                {"entity_id": "example:na", "role": "reactant", "location_side": "out"},
                {"entity_id": "example:na", "role": "product", "location_side": "in"},
            ],
        )
    )
    dataset = Dataset()
    dataset.records["reaction_event"].append(LoadedRecord("reaction_event", event, "t:1"))
    registry = PrefixRegistry.load()
    restored = from_graph(to_graph(dataset, registry), registry)
    assert [canonical_dict(r) for r in restored.of("reaction_event")] == [canonical_dict(event)]
