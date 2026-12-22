"""Unofficial Finanzguru CLI package."""

from __future__ import annotations

from .config import APP_VERSION
from .cli import main

__version__ = APP_VERSION
__all__ = ["main", "__version__"]
