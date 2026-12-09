"""LCB-KG: Large Cellular Biology Knowledge Graph."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("lcbkg")
except PackageNotFoundError:  # pragma: no cover - only when run from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
