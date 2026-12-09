"""Smoke tests for the S0-01 scaffold (gate G0: offline install + tests)."""

from __future__ import annotations

import pytest

import lcbkg
from lcbkg import cli

SUBPACKAGES = [
    "sources",
    "normalize",
    "validate",
    "store",
    "query",
    "project",
    "models",
    "provenance",
    "reports",
]


def test_version_is_set() -> None:
    assert lcbkg.__version__
    assert lcbkg.__version__ != "0.0.0+unknown", "package should be installed for tests"


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackages_import(name: str) -> None:
    module = __import__(f"lcbkg.{name}", fromlist=["__name__"])
    assert module.__name__ == f"lcbkg.{name}"


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert lcbkg.__version__ in capsys.readouterr().out


def test_cli_no_args_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 0
    assert "usage: lcbkg" in capsys.readouterr().out


def test_cli_rejects_unimplemented_subcommand() -> None:
    # Proposed commands must not silently succeed before they are implemented.
    with pytest.raises(SystemExit) as exc:
        cli.main(["build"])
    assert exc.value.code == 2
