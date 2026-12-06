"""Resolve the release target from the checkout and the packaged updater identity."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from yt_downloader import distribution


def repository_for_origin(origin: str, expected: str, hosted: str | None) -> str:
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)",
        origin.removesuffix("/").removesuffix(".git"),
    )
    if not match or match[1].casefold() != expected.casefold():
        raise ValueError("origin must match the packaged repository in distribution.py")
    if hosted is not None and hosted.casefold() != expected.casefold():
        raise ValueError(
            "GitHub Actions repository differs from the packaged repository"
        )
    return expected


def validate_distribution() -> None:
    publisher = distribution.WINDOWS_PUBLISHER
    if not publisher.isprintable() or publisher != publisher.strip() or not publisher:
        raise ValueError("Unsupported Windows publisher name")
    if not re.fullmatch(r"[A-Z0-9]{10}", distribution.MACOS_TEAM_ID):
        raise ValueError("Invalid Apple signing team")
    host = distribution.SITE_HOST
    preview = urlsplit(distribution.PREVIEW_ORIGIN)
    if (
        not re.fullmatch(r"[a-z0-9.-]+", host)
        or preview.scheme != "https"
        or not preview.hostname
        or preview.netloc != preview.hostname
        or preview.path
        or preview.query
        or preview.fragment
        or preview.hostname == host
    ):
        raise ValueError("Configure separate HTTPS production and QA hosts")
    if distribution.GITHUB_REPOSITORY.casefold() == "snowfallhd/vodforge":
        return
    upstream_hosts = {
        "getvodforge.com",
        "vodforge-preview.little-mountain-f558.workers.dev",
    }
    if (
        host.rstrip(".") in upstream_hosts
        or preview.hostname.rstrip(".") in upstream_hosts
        or distribution.MACOS_TEAM_ID == "76G5W4954G"
        or publisher == "Kryden Ventures, LLC"
    ):
        raise ValueError(
            "Replace upstream service and signer identities before releasing a fork"
        )
    config = Path(__file__).resolve().parents[1] / "assets/posthog-public-config.json"
    provider = json.loads(config.read_text(encoding="utf-8"))
    if provider.get("capture_enabled") and (
        provider.get("project_id") == 664300
        or hashlib.sha256(provider.get("public_key", "").encode()).hexdigest()
        == "61a731160c154bd505a76fc3fb3dd02630021c0c9c77e5ffae910e443d29c072"
    ):
        raise ValueError("Disable provider capture or configure your own project")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        version = os.environ.get("RELEASE_VERSION")
        if version is not None and not re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version
        ):
            raise ValueError("Invalid release version")
        for arguments in (["get-url", "--all"], ["get-url", "--push", "--all"]):
            origin = subprocess.check_output(
                ["git", "remote", *arguments, "origin"], text=True
            )
            repository_for_origin(
                origin.strip(),
                distribution.GITHUB_REPOSITORY,
                os.environ.get("GITHUB_REPOSITORY"),
            )
        validate_distribution()
    except (ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Release target refused: {exc}\n")
    print(distribution.GITHUB_REPOSITORY)


if __name__ == "__main__":
    main()
