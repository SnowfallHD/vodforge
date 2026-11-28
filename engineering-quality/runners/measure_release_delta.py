"""Measure an offline update between two published artifacts without installing either."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def measure(
    base: Path, target: Path, base_sha256: str, target_sha256: str, work: Path
) -> dict:
    if digest(base) != base_sha256 or digest(target) != target_sha256:
        raise ValueError("Release input does not match its published SHA-256.")
    with TemporaryDirectory(dir=work) as temporary:
        patch = Path(temporary) / "update.zst"
        restored = Path(temporary) / "reconstructed"
        started = time.monotonic()
        source = f"--patch-from={base}"
        subprocess.run(
            ["zstd", "-q", "-7", "-T1", source, str(target), "-o", str(patch)],
            check=True,
        )
        created = time.monotonic()
        subprocess.run(
            ["zstd", "-q", "-d", "-M1024MB", source, str(patch), "-o", str(restored)],
            check=True,
        )
        decoded = time.monotonic()
        rebuilt = digest(restored)
        if rebuilt != target_sha256:
            raise ValueError(
                "Reconstructed artifact differs from the published signed target."
            )
        return {
            "base": base.name,
            "target": target.name,
            "base_sha256": base_sha256,
            "published_target_sha256": target_sha256,
            "reconstructed_sha256": rebuilt,
            "target_bytes": target.stat().st_size,
            "patch_bytes": patch.stat().st_size,
            "patch_sha256": digest(patch),
            "saved_percent": round(
                100 * (1 - patch.stat().st_size / target.stat().st_size), 2
            ),
            "create_seconds": round(created - started, 3),
            "restore_seconds": round(decoded - created, 3),
            "tool": subprocess.check_output(["zstd", "--version"], text=True).strip(),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--base-sha256", required=True)
    parser.add_argument("--target-sha256", required=True)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            measure(
                args.base, args.target, args.base_sha256, args.target_sha256, args.work
            ),
            indent=2,
        )
    )
