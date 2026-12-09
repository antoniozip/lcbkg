"""Pinned content hash of the synthetic v0.1 fixture build (gate G2 regression).

If this fails, the canonical form, the fixtures or the validation outcome changed.
That may be intended: confirm the change is deliberate, then update the pinned value
and record the reason in the commit message. Never update it to silence a failure.
"""

from __future__ import annotations

from pathlib import Path

from lcbkg.contracts.build import BuildConfig
from lcbkg.store.build import build

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_v0_1"
PINNED_CONTENT_HASH = "6d76b12333920092f6a7f3f0fe585dabacdcde57644ade919d61597b1e3cb110"


def test_synthetic_fixture_content_hash_is_pinned(tmp_path: Path) -> None:
    manifest = build(BuildConfig(input=str(FIXTURES), shacl=False), tmp_path / "store")
    assert manifest.content_hash == PINNED_CONTENT_HASH
