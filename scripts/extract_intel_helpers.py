"""Take the Intel FFmpeg, ffprobe and Deno out of a published universal app.

Homebrew stopped providing ready-made Intel packages, so an Intel runner can no
longer install these tools in a usable time. The Intel copies that shipped in a
published, notarized VODForge release are reused instead. The archive is pinned
by SHA-256 below; `scripts/assemble_universal_helpers.py` then combines the
folder written here with the Apple silicon helpers collected on the runner.

    gh release download v0.3.1 --repo SnowfallHD/vodforge \
        --pattern VODForge-macOS-universal2-v0.3.1.zip --dir build/intel-source
    python -m scripts.extract_intel_helpers \
        --archive build/intel-source/VODForge-macOS-universal2-v0.3.1.zip \
        --output build/helpers-x64

To move to newer Intel tools, publish an archive that holds them and change the
three values below together.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.assemble_universal_helpers import HELPERS, PRIVATE_PREFIX

SOURCE_REPOSITORY = "SnowfallHD/vodforge"
SOURCE_TAG = "v0.3.1"
SOURCE_ASSET = "VODForge-macOS-universal2-v0.3.1.zip"
SOURCE_SHA256 = "ed7a32ca0b7be1e83641882c08d3a4349a3bace2af9b3e3785a285845f871d25"
HELPER_FOLDER = "VODForge.app/Contents/Frameworks"
ARCH = "x86_64"


def _run(args: list[str]) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def original_name(name: str) -> str | None:
    """The helper's own file name, or None for a file that is not a helper."""
    if name in HELPERS:
        return name
    if name.startswith(PRIVATE_PREFIX) and name.endswith(".dylib"):
        return name.removeprefix(PRIVATE_PREFIX)
    return None


def original_reference(reference: str) -> str:
    """A load command with the bundled private prefix removed from its file name."""
    folder, _, name = reference.rpartition("/")
    name = name.removeprefix(PRIVATE_PREFIX)
    return f"{folder}/{name}" if folder else name


def verify_archive(archive: Path, expected: str = SOURCE_SHA256) -> None:
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(
            f"{archive.name} is not the pinned archive: {digest.hexdigest()}"
        )


def extract(folder: Path, output: Path, run=_run) -> dict:
    """Write each helper's Intel half from `folder` to `output` under its own name."""
    if output.exists():
        raise ValueError(f"Refusing existing output: {output}")
    names = {}
    for path in sorted(folder.iterdir()):
        name = original_name(path.name)
        if name is None or path.is_symlink() or not path.is_file():
            continue
        architectures = run(["/usr/bin/lipo", "-archs", str(path)]).split()
        if ARCH in architectures:
            names[name] = (path, architectures)
    if not HELPERS <= names.keys():
        raise ValueError(f"Missing Intel helper: {sorted(HELPERS - names.keys())}")
    output.mkdir(parents=True)
    files = {}
    for name, (path, architectures) in names.items():
        target = output / name
        if architectures == [ARCH]:
            shutil.copyfile(path, target)
        else:
            run(["/usr/bin/lipo", "-thin", ARCH, str(path), "-output", str(target)])
        target.chmod(0o755)
        for line in run(["/usr/bin/otool", "-L", str(target)]).splitlines():
            reference = line.strip().split(" (compatibility version")[0]
            if line.startswith("\t") and PRIVATE_PREFIX in reference:
                run(
                    [
                        "/usr/bin/install_name_tool",
                        "-change",
                        reference,
                        original_reference(reference),
                        str(target),
                    ]
                )
        if name.endswith(".dylib"):
            run(["/usr/bin/install_name_tool", "-id", "@rpath/" + name, str(target)])
        # Editing a load command invalidates the published signature. The app
        # build signs every file again.
        run(["/usr/bin/codesign", "--force", "--sign", "-", str(target)])
        files[name] = {
            "source": path.name,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        }
    receipt = {
        "architecture": ARCH,
        "source": {
            "repository": SOURCE_REPOSITORY,
            "tag": SOURCE_TAG,
            "asset": SOURCE_ASSET,
            "sha256": SOURCE_SHA256,
        },
        "files": files,
    }
    (output.parent / f"{output.name}-receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n"
    )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    verify_archive(args.archive)
    with tempfile.TemporaryDirectory() as unpacked:
        _run(["/usr/bin/ditto", "-x", "-k", str(args.archive), unpacked])
        receipt = extract(Path(unpacked) / HELPER_FOLDER, args.output)
    print(f"Extracted {len(receipt['files'])} Intel files into {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
