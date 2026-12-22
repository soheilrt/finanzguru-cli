#!/usr/bin/env python3
"""PyInstaller entry point for the single-file executable."""

from finanzguru_cli.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
