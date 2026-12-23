"""Self-update support for standalone binaries and Python installations."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ..config import APP_VERSION, USER_AGENT
from ..formatting import eprint

DEFAULT_REPO = "soheilrt/finanzguru-cli"


def parse_version(value: str) -> tuple[int, ...]:
    text = str(value or "").strip().lstrip("vV")
    text = text.split("-", 1)[0].split("+", 1)[0]
    parts = []
    for piece in text.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer_version(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def normalize_tag(version: str) -> str:
    text = str(version or "").strip()
    if not text:
        return text
    return text if text.lower().startswith("v") else f"v{text}"


def asset_name_for_platform(system: str | None = None, machine: str | None = None) -> str | None:
    system_name = (system or platform.system()).lower()
    machine_name = (machine or platform.machine()).lower()
    if system_name == "linux":
        if machine_name in ("x86_64", "amd64"):
            return "finanzguru-linux-x86_64"
        if machine_name in ("aarch64", "arm64"):
            return "finanzguru-linux-arm64"
        return None
    if system_name == "windows":
        if machine_name in ("x86_64", "amd64"):
            return "finanzguru-windows-x86_64.exe"
        return None
    # macOS has no prebuilt CI asset; update falls back to building from source
    # via the official installer script.
    return None


def source_install_dir_for_target(target: Path) -> Path:
    """Return the CLI install directory for a frozen executable target.

    POSIX source installs use an onedir bundle at ``<install_dir>/<name>.bundle``
    with a launcher symlink at ``<install_dir>/<name>``; the running executable is
    the bundle binary, so its installer directory is the symlink directory.
    """
    parent = target.parent
    if (
        os.name != "nt"
        and parent.name.endswith(".bundle")
        and (parent / "_internal").is_dir()
    ):
        return parent.parent
    return parent


class UpdateService:
    """Resolves GitHub releases and installs a newer CLI version."""

    def __init__(self, repo: str | None = None, timeout: float = 60.0):
        self.repo = repo or os.environ.get("FINANZGURU_REPO") or DEFAULT_REPO
        self.timeout = timeout

    # ----- GitHub release lookups

    def _request_bytes(self, url: str, *, accept: str = "application/vnd.github+json") -> bytes:
        request = urllib.request.Request(
            url,
            headers={"Accept": accept, "User-Agent": USER_AGENT},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", "replace")[:300]
            except Exception:
                detail = ""
            raise RuntimeError(f"GitHub request failed ({exc.code}) for {url}: {detail}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error contacting {url}: {exc.reason}") from None

    def fetch_release(self, version: str | None = None) -> dict:
        if version:
            tag = normalize_tag(version)
            url = f"https://api.github.com/repos/{self.repo}/releases/tags/{tag}"
        else:
            url = f"https://api.github.com/repos/{self.repo}/releases/latest"
        raw = self._request_bytes(url)
        data = json.loads(raw.decode("utf-8", "replace"))
        if not isinstance(data, dict) or not data.get("tag_name"):
            raise RuntimeError(f"Unexpected GitHub release response from {url}")
        return data

    @staticmethod
    def asset_url(release: dict, asset_name: str | None) -> str | None:
        if not asset_name:
            return None
        for asset in release.get("assets") or []:
            if asset.get("name") == asset_name:
                return asset.get("browser_download_url")
        return None

    def download(self, url: str, destination: Path) -> int:
        destination.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(
            url, headers={"Accept": "application/octet-stream", "User-Agent": USER_AGENT},
        )
        total = 0
        try:
            with urllib.request.urlopen(request, timeout=max(self.timeout, 180)) as response:
                with destination.open("wb") as handle:
                    while True:
                        chunk = response.read(1024 * 64)
                        if not chunk:
                            break
                        handle.write(chunk)
                        total += len(chunk)
        except urllib.error.HTTPError as exc:
            try:
                destination.unlink()
            except FileNotFoundError:
                pass
            raise RuntimeError(f"Download failed ({exc.code}) for {url}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error downloading {url}: {exc.reason}") from None
        if total == 0:
            try:
                destination.unlink()
            except FileNotFoundError:
                pass
            raise RuntimeError(f"Downloaded file is empty: {url}")
        return total

    # ----- installation methods

    @staticmethod
    def _replace_binary(target: Path, new_binary: Path) -> None:
        if os.name == "nt":
            backup = target.with_name(target.name + ".old")
            try:
                if backup.exists():
                    backup.unlink()
            except OSError:
                pass
            if target.exists():
                os.replace(target, backup)
            os.replace(new_binary, target)
            try:
                if backup.exists():
                    backup.unlink()
            except OSError:
                # The old executable is still memory-mapped while this process runs;
                # it can be removed after exit.
                pass
        else:
            os.chmod(new_binary, 0o755)
            os.replace(new_binary, target)

    def install_binary_asset(self, release: dict, target: Path, asset_name: str | None) -> dict | None:
        url = self.asset_url(release, asset_name)
        if not url:
            return None
        temp = target.with_name(target.name + ".download")
        if temp.exists():
            temp.unlink()
        eprint(f"Downloading {asset_name}...")
        size = self.download(url, temp)
        self._replace_binary(target, temp)
        return {"method": "binary", "asset": asset_name, "url": url, "size": size}

    def install_via_installer(self, release: dict, target: Path) -> dict:
        tag = str(release.get("tag_name") or "").strip()
        if not tag:
            raise RuntimeError("Release has no tag_name")
        temp_script = target.with_name(
            "finanzguru-install.ps1" if os.name == "nt" else "finanzguru-install.sh"
        )
        install_dir = source_install_dir_for_target(target)
        if os.name == "nt":
            url = f"https://raw.githubusercontent.com/{self.repo}/{tag}/install.ps1"
            eprint("No prebuilt asset for this platform; downloading installer for local source build...")
            self.download(url, temp_script)
            command = [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(temp_script),
                "-Version", tag, "-FromSource", "-InstallDir", str(install_dir), "-NoPathUpdate",
            ]
        else:
            url = f"https://raw.githubusercontent.com/{self.repo}/{tag}/install.sh"
            eprint("No prebuilt asset for this platform; downloading installer for local source build...")
            self.download(url, temp_script)
            command = [
                "sh", str(temp_script), "--version", tag, "--from-source", "--dir", str(install_dir),
            ]
        try:
            result = subprocess.run(command)
            if result.returncode != 0:
                raise RuntimeError(f"installer exited with code {result.returncode}")
        finally:
            try:
                temp_script.unlink()
            except OSError:
                pass
        return {"method": "installer-source", "tag": tag, "installer": url, "target": str(target)}

    def pip_update(self, tag: str | None = None) -> dict:
        spec = f"git+https://github.com/{self.repo}.git"
        if tag:
            spec += f"@{tag}"
        command = [
            sys.executable, "-m", "pip", "install", "--upgrade",
            "--disable-pip-version-check", spec,
        ]
        eprint(f"Updating Python package from {spec}...")
        result = subprocess.run(command)
        if result.returncode != 0:
            raise RuntimeError(
                f"pip exited with code {result.returncode}; run manually: "
                + " ".join(command[1:])
            )
        return {"method": "pip", "spec": spec}

    @staticmethod
    def release_version(release: dict) -> str:
        tag = str(release.get("tag_name") or "")
        return tag.lstrip("vV") or APP_VERSION
