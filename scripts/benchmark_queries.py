"""Query latency on one store (G3). Usage: python scripts/benchmark_queries.py STORE OUT.json"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.query.commands import DEFAULT_RELATION_REGISTRY, load_input
from lcbkg.query.context import ContextMode, ContextQuery
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.paths import find_paths
from lcbkg.query.pathways import pathways_for
from lcbkg.query.reactions import reactions_for

HUMAN = "NCBITaxon:9606"
REPEATS = 5


def timed(fn: Callable[[], object], repeats: int = REPEATS) -> dict[str, float | int]:
    seconds = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        seconds.append(time.perf_counter() - start)
    return {
        "runs": repeats,
        "median_s": round(statistics.median(seconds), 3),
        "min_s": round(min(seconds), 3),
        "max_s": round(max(seconds), 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    load_start = time.perf_counter()
    dataset, origin = load_input(args.store)
    load_s = time.perf_counter() - load_start
    predicates = PredicateRegistry.load(DEFAULT_RELATION_REGISTRY)
    capable_of = predicates.by_label("capable of").predicate_id
    policy = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN, mode=ContextMode.PERMISSIVE))
    projection = project_causal(dataset, predicates, policy)
    queries: dict[str, Callable[[], object]] = {
        "entity_index_build": lambda: EntityIndex(dataset),
        "causal_projection_human_permissive": lambda: project_causal(dataset, predicates, policy),
        "paths_AMPK_to_autophagy": lambda: find_paths(
            projection, "signor:SIGNOR-C15", "signor:SIGNOR-PH31"
        ),
        "reactions_AMP_conjugates_human": lambda: reactions_for(
            dataset,
            "CHEBI:16027",
            expand=frozenset(["conjugates"]),
            taxon_id=HUMAN,
            capable_of=capable_of,
        ),
        "pathways_PRKAA1_human": lambda: pathways_for(
            dataset,
            "uniprot:Q13131",
            predicates=predicates,
            taxon_id=HUMAN,
            expand=frozenset(),
        ),
    }
    report = {
        "store": str(args.store),
        "input": origin,
        "content_hash": json.loads((args.store / "build_manifest.json").read_text())[
            "content_hash"
        ],
        "host": platform.node(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpus": os.cpu_count(),
        "load_average_at_start": [round(x, 1) for x in os.getloadavg()],
        "store_load_and_verify_s": round(load_s, 2),
        "queries": {name: timed(fn) for name, fn in queries.items()},
    }
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    sys.stdout.write(args.output.read_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
