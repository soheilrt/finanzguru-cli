#!/usr/bin/env python3
"""Build a standalone single-file `finanzguru` executable for the current OS.

PyInstaller cannot cross-compile: run this script on each target platform
(Linux, macOS, Windows) or use the GitHub Actions matrix in
`.github/workflows/build.yml` which builds all platforms and attaches the
binaries to tagged releases.

Usage:
    python -m pip install -r requirements-build.txt
    python scripts/build.py
    python scripts/build.py --onedir        # directory bundle instead of one file

Output:
    dist/finanzguru        (Linux/macOS)
    dist\\finanzguru.exe    (Windows)
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ENTRY = ROOT / "scripts" / "entry.py"
APP_NAME = "finanzguru"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build a standalone finanzguru binary for the current platform.",
        epilog="PyInstaller builds only for the host OS/architecture.",
    )
    parser.add_argument("--name", default=APP_NAME, help=f"Binary name (default: {APP_NAME})")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist",
                        help="Directory for the final binary (default: ./dist)")
    parser.add_argument("--onedir", action="store_true",
                        help="Build a one-directory bundle instead of a single file")
    parser.add_argument("--strip", action="store_true",
                        help="Strip symbols (Linux/macOS; requires the strip tool)")
    parser.add_argument("--target-arch", default=None,
                        help="macOS only: x86_64, arm64 or universal2 (default on macOS: universal2; "
                             "universal2 requires a universal2 Python build)")
    args = parser.parse_args()

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print(
            "PyInstaller is not installed. Install the build requirements first:\n"
            "  python -m pip install -r requirements-build.txt",
            file=sys.stderr,
        )
        return 1

    output_dir = args.output_dir.resolve()
    work_dir = ROOT / "build" / "pyinstaller"
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name", args.name,
        "--console",
        "--paths", str(SRC),
        "--distpath", str(output_dir),
        "--workpath", str(work_dir / "work"),
        "--specpath", str(work_dir),
    ]
    if not args.onedir:
        command.append("--onefile")
    if args.strip and platform.system() != "Windows":
        command.append("--strip")
    if platform.system() == "Darwin":
        # Build one universal2 Mach-O (arm64 + x86_64) by default when Python
        # itself is universal2 (actions/setup-python >= 3.11 provides this).
        command.extend(["--target-arch", args.target_arch or "universal2"])
    elif args.target_arch:
        print("--target-arch is only supported on macOS builds.", file=sys.stderr)
        return 2
    command.append(str(ENTRY))

    print("Running:", " ".join(command), flush=True)
    completed = __import__("subprocess").run(command, cwd=str(ROOT))
    if completed.returncode != 0:
        return completed.returncode

    suffix = ".exe" if platform.system() == "Windows" else ""
    if args.onedir:
        binary = output_dir / args.name / f"{args.name}{suffix}"
    else:
        binary = output_dir / f"{args.name}{suffix}"
    if not binary.exists():
        print(f"Build finished but binary was not found at {binary}", file=sys.stderr)
        return 1
    print(f"\nBuilt {binary}")
    print(f"  platform: {platform.system().lower()}/{platform.machine()}")
    print(f"  size:     {binary.stat().st_size:,} bytes")
    print(f"  sha256:   {_sha256(binary)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
