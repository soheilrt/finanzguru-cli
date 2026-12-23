"""Self-update command."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from ..config import APP_VERSION
from ..formatting import emit_json, eprint
from ..services.update import (
    DEFAULT_REPO,
    UpdateService,
    asset_name_for_platform,
    is_newer_version,
    normalize_tag,
    parse_version,
)
from .base import Command
from .common import add_common_arguments


class UpdateCommand(Command):
    name = "update"
    aliases = ("self-update", "upgrade")
    help = "Update the CLI to the latest or a specific release"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("--check", action="store_true",
                            help="Only check the latest version; do not install anything")
        parser.add_argument("--version", "--tag", "--target-version", dest="target_version", default=None,
                            help="Install a specific release tag/version (e.g. v0.7.3 or 0.7.3)")
        parser.add_argument("--force", action="store_true",
                            help="Reinstall even if the current version is already up to date")
        parser.add_argument("--target", type=Path, default=None,
                            help="Override the binary path to replace (advanced/testing)")
        parser.add_argument("--repo", default=os.environ.get("FINANZGURU_REPO") or DEFAULT_REPO,
                            help=f"GitHub repository (default: {DEFAULT_REPO})")

    def run(self, args: argparse.Namespace) -> int:
        service = UpdateService(repo=args.repo)
        current = APP_VERSION
        release = service.fetch_release(args.target_version)
        tag = str(release.get("tag_name") or normalize_tag(args.target_version or ""))
        latest = service.release_version(release)
        newer = is_newer_version(latest, current)
        up_to_date = not newer

        frozen = bool(getattr(sys, "frozen", False))
        if args.target is not None:
            target: Path | None = Path(args.target).expanduser().resolve()
        elif frozen:
            target = Path(sys.executable).resolve()
        else:
            target = None
        asset_name = asset_name_for_platform()

        info = {
            "currentVersion": current,
            "latestVersion": latest,
            "tag": tag,
            "upToDate": up_to_date,
            "updateAvailable": newer,
            "frozen": frozen,
            "asset": asset_name,
            "target": str(target) if target else None,
        }

        if args.check:
            if args.json:
                emit_json(info)
                return 0
            print(f"Current version: {current}")
            print(f"Latest release:  {latest} ({tag})")
            if newer:
                print(f"Update available: {current} -> {latest}")
            else:
                print("Already up to date.")
            return 0

        if up_to_date and not args.force:
            if args.json:
                info["action"] = "none"
                emit_json(info)
            else:
                print(f"Already up to date (v{current}).")
            return 0

        eprint(f"Updating finanzguru {current} -> {latest} ({tag})...")
        try:
            if frozen or args.target is not None:
                if target is None:
                    raise RuntimeError("No target binary path could be determined")
                result = service.install_binary_asset(release, target, asset_name)
                if result is None:
                    result = service.install_via_installer(release, target)
            else:
                result = service.pip_update(tag)
        except Exception as exc:
            raise RuntimeError(f"Update failed: {exc}") from None

        info["action"] = "updated"
        info["result"] = result
        if args.json:
            emit_json(info)
        elif frozen or args.target is not None:
            print(f"Updated {target} to {tag}.")
        else:
            print(f"Updated Python package to {tag}; restart finanzguru to use the new version.")
        return 0


class VersionCommand(Command):
    name = "version"
    aliases = ("ver",)
    help = "Show the installed CLI version and whether an update is available"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        add_common_arguments(parser)
        parser.add_argument("--offline", "--no-check", dest="offline", action="store_true",
                            help="Only show the installed version; do not contact GitHub")
        parser.add_argument("--repo", default=os.environ.get("FINANZGURU_REPO") or DEFAULT_REPO,
                            help=f"GitHub repository (default: {DEFAULT_REPO})")

    def run(self, args: argparse.Namespace) -> int:
        installed = APP_VERSION
        frozen = bool(getattr(sys, "frozen", False))
        executable = str(Path(sys.executable).resolve()) if frozen else None
        info: dict = {
            "installedVersion": installed,
            "latestVersion": None,
            "tag": None,
            "upToDate": None,
            "updateAvailable": None,
            "aheadOfLatest": None,
            "frozen": frozen,
            "executable": executable,
            "repo": args.repo,
        }
        check_error = None
        if not args.offline:
            try:
                service = UpdateService(repo=args.repo)
                release = service.fetch_release()
                latest = service.release_version(release)
                tag = str(release.get("tag_name") or normalize_tag(latest))
                newer = is_newer_version(latest, installed)
                ahead = parse_version(installed) > parse_version(latest)
                info.update({
                    "latestVersion": latest,
                    "tag": tag,
                    "upToDate": not newer,
                    "updateAvailable": newer,
                    "aheadOfLatest": ahead,
                })
            except Exception as exc:
                check_error = str(exc)
                info["error"] = check_error

        if args.json:
            emit_json(info)
            return 0

        print(f"installed   v{installed}")
        if frozen:
            print(f"binary      {executable}")
        else:
            print("install     python package")
        if args.offline:
            print("latest      not checked (--offline)")
        elif check_error:
            print(f"latest      unavailable ({check_error})")
        else:
            print(f"latest      v{info['latestVersion']} ({info['tag']})")
            if info["updateAvailable"]:
                print(f"status      update available: v{installed} -> v{info['latestVersion']} "
                      "(run `finanzguru update`)")
            elif info["aheadOfLatest"]:
                print("status      up to date (installed version is ahead of the latest release)")
            else:
                print("status      up to date")
        return 0
