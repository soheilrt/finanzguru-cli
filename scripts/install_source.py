#!/usr/bin/env python3
"""Build finanzguru locally from the checked-out source tree and install it.

Used by install.sh / install.ps1 when building from source (or as an automatic
fallback when no prebuilt release asset is available for the machine). Creates
a temporary virtual environment, installs PyInstaller, builds the executable,
and installs it into the requested install directory.

On POSIX platforms the default is a fast-startup onedir bundle at
``<install_dir>/finanzguru.bundle`` exposed by a symlink at
``<install_dir>/finanzguru``. Use ``--onefile`` to force the legacy single-file
PyInstaller executable instead.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INSTALL_DIR = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    / "Programs" / "finanzguru"
    if os.name == "nt"
    else Path.home() / ".local" / "bin"
)


def _run(command: list[str], *, cwd: Path = ROOT) -> None:
    print("+", " ".join(command), flush=True)
    result = subprocess.run(command, cwd=str(cwd))
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def _venv_python(env_dir: Path) -> Path:
    if os.name == "nt":
        return env_dir / "Scripts" / "python.exe"
    return env_dir / "bin" / "python"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build and install finanzguru from source using a temporary venv.",
    )
    parser.add_argument(
        "--install-dir", type=Path, default=DEFAULT_INSTALL_DIR,
        help=f"Install directory (default: {DEFAULT_INSTALL_DIR})",
    )
    parser.add_argument("--name", default="finanzguru", help="Binary name (default: finanzguru)")
    parser.add_argument(
        "--target-arch", default=None,
        help="macOS only: x86_64 or arm64 (passed to scripts/build.py)",
    )
    parser.add_argument(
        "--onefile", action="store_true",
        help="Build the legacy single-file executable instead of the faster onedir bundle (POSIX)",
    )
    args = parser.parse_args()
    use_onedir = os.name != "nt" and not args.onefile

    if not (ROOT / "src" / "finanzguru_cli").is_dir():
        print(f"error: source package not found under {ROOT / 'src'}", file=sys.stderr)
        return 1
    requirements = ROOT / "requirements-build.txt"
    if not requirements.exists():
        print(f"error: missing {requirements}", file=sys.stderr)
        return 1

    install_dir = args.install_dir.expanduser().resolve()
    try:
        install_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"error: cannot create {install_dir}: {exc}", file=sys.stderr)
        return 1
    if not os.access(install_dir, os.W_OK):
        print(f"error: install directory is not writable: {install_dir}", file=sys.stderr)
        return 1

    suffix = ".exe" if os.name == "nt" else ""
    target = install_dir / f"{args.name}{suffix}"

    with tempfile.TemporaryDirectory(prefix="finanzguru-build-") as tmp:
        tmp_path = Path(tmp)
        env_dir = tmp_path / "venv"
        print("Creating temporary build environment...", flush=True)
        venv.EnvBuilder(with_pip=True).create(env_dir)
        venv_python = _venv_python(env_dir)

        print("Installing build dependency (PyInstaller)...", flush=True)
        _run([
            str(venv_python), "-m", "pip", "install",
            "--disable-pip-version-check", "--quiet", "-r", str(requirements),
        ])

        dist_dir = tmp_path / "dist"
        build_command = [
            str(venv_python), str(ROOT / "scripts" / "build.py"),
            "--name", args.name,
            "--output-dir", str(dist_dir),
        ]
        if args.target_arch:
            build_command.extend(["--target-arch", args.target_arch])
        if use_onedir:
            build_command.append("--onedir")
        _run(build_command)

        if use_onedir:
            built_dir = dist_dir / args.name
            built_binary = built_dir / args.name
            if not built_binary.exists():
                print(f"error: build completed but {built_binary} was not produced", file=sys.stderr)
                return 1
            bundle_dir = install_dir / f"{args.name}.bundle"
            staging = install_dir / f".{args.name}.bundle.new.{os.getpid()}"
            backup = install_dir / f".{args.name}.bundle.old.{os.getpid()}"
            for path in (staging, backup):
                if path.exists():
                    shutil.rmtree(path)
            shutil.copytree(built_dir, staging, symlinks=True)
            os.chmod(staging / args.name, 0o755)
            if bundle_dir.exists():
                os.replace(bundle_dir, backup)
            os.replace(staging, bundle_dir)
            if backup.exists():
                shutil.rmtree(backup)
            link_tmp = install_dir / f".{args.name}.link.{os.getpid()}"
            try:
                link_tmp.unlink()
            except FileNotFoundError:
                pass
            os.symlink(str(Path(bundle_dir.name) / args.name), link_tmp)
            try:
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                os.replace(link_tmp, target)
            finally:
                try:
                    link_tmp.unlink()
                except FileNotFoundError:
                    pass
            print(f"Installed {target} -> {bundle_dir}")
        else:
            built = dist_dir / f"{args.name}{suffix}"
            if not built.exists():
                print(f"error: build completed but {built} was not produced", file=sys.stderr)
                return 1

            part = target.with_name(target.name + ".part")
            shutil.copy2(built, part)
            os.chmod(part, 0o755)
            os.replace(part, target)
            print(f"Installed {target}")

    subprocess.run([str(target), "--version"], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
