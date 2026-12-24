"""Private universal signing. Only the bundled Deno may generate code.

The app itself has no entitlements on either architecture. Deno's JavaScript
engine cannot start under the hardened runtime without permission to create
executable memory: ``allow-jit`` on Apple silicon, and
``allow-unsigned-executable-memory`` on Intel, where ``allow-jit`` is not enough.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import subprocess
from pathlib import Path

from scripts.macos_native_closure import audit_payload

DENO_ENTITLEMENTS = {
    "com.apple.security.cs.allow-jit": True,
    "com.apple.security.cs.allow-unsigned-executable-memory": True,
}


def check_deno_executes(deno: Path, run, architectures=("arm64", "x86_64")) -> None:
    """Run a script on each architecture. ``--version`` never starts the engine."""
    for arch in architectures:
        output = run(
            ["/usr/bin/arch", f"-{arch}", str(deno), "eval", "console.log(6 * 7)"]
        )
        if output.strip() != "42":
            raise ValueError(f"Signed Deno cannot run JavaScript on {arch}")


def sign(app: Path, output: Path, *, identity: str, profile: str, run=None):
    if output.exists():
        raise ValueError("Refusing existing signing output")
    if run is None:
        run = lambda args: subprocess.check_output(args, text=True)
    closure = audit_payload(app, run)
    if not closure["qualified"]:
        raise ValueError("Universal dependency closure failed")
    output.mkdir(parents=True)
    empty = output / "empty-entitlements.plist"
    empty.write_bytes(plistlib.dumps({}))
    # Explicitly empty, including on Intel. Do not run the historical script
    # which applies Intel's compatibility entitlement to the entire fat binary.
    run(
        [
            "/usr/bin/codesign",
            "--force",
            "--deep",
            "--strict",
            "--options",
            "runtime",
            "--timestamp",
            "--entitlements",
            str(empty),
            "--sign",
            identity,
            str(app),
        ]
    )
    # Re-sign Deno alone, then reseal the app around it without --deep, which
    # would replace Deno's entitlement again.
    jit = output / "deno-entitlements.plist"
    jit.write_bytes(plistlib.dumps(DENO_ENTITLEMENTS))
    deno = app / "Contents" / "Frameworks" / "deno"
    for target, allowed in [(deno, jit), (app, empty)]:
        run(
            [
                "/usr/bin/codesign",
                "--force",
                "--strict",
                "--options",
                "runtime",
                "--timestamp",
                "--entitlements",
                str(allowed),
                "--sign",
                identity,
                str(target),
            ]
        )

    def read_entitlements(target, arch):
        text = run(
            [
                "/usr/bin/codesign",
                "--display",
                "--arch",
                arch,
                "--entitlements",
                ":-",
                str(target),
            ]
        )
        return plistlib.loads(text.encode()) if text.strip() else {}

    entitlements = {}
    deno_entitlements = {}
    for arch in ["arm64", "x86_64"]:
        entitlements[arch] = read_entitlements(app, arch)
        if entitlements[arch]:
            raise ValueError("Unexpected universal executable entitlement")
        deno_entitlements[arch] = read_entitlements(deno, arch)
        if deno_entitlements[arch] != DENO_ENTITLEMENTS:
            raise ValueError("Unexpected Deno entitlement")
    check_deno_executes(deno, run)
    run(
        [
            "/usr/bin/codesign",
            "--verify",
            "--deep",
            "--strict",
            "--all-architectures",
            str(app),
        ]
    )
    archive = output / "VODForge-notary.zip"
    run(
        [
            "/usr/bin/ditto",
            "-c",
            "-k",
            "--sequesterRsrc",
            "--keepParent",
            str(app),
            str(archive),
        ]
    )
    result = json.loads(
        run(
            [
                "/usr/bin/xcrun",
                "notarytool",
                "submit",
                str(archive),
                "--keychain-profile",
                profile,
                "--wait",
                "--output-format",
                "json",
            ]
        )
    )
    (output / "notary-result.json").write_text(json.dumps(result, indent=2) + "\n")
    if result.get("status") != "Accepted":
        raise ValueError("Apple notarization not accepted; result preserved")
    run(["/usr/bin/xcrun", "stapler", "staple", str(app)])
    run(["/usr/bin/xcrun", "stapler", "validate", str(app)])
    run(
        [
            "/usr/bin/codesign",
            "--verify",
            "--deep",
            "--strict",
            "--all-architectures",
            str(app),
        ]
    )
    run(["/usr/sbin/spctl", "--assess", "--type", "execute", "--verbose=2", str(app)])
    receipt = {
        "app": str(app),
        "identity": identity,
        "entitlements": entitlements,
        "deno_entitlements": deno_entitlements,
        "notary": result,
        "scope": "Private Developer ID/notarized candidate with an unentitled app and executable-memory entitlements on Deno only; native/Intel runtime compatibility not established",
    }
    (output / "signing-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--identity",
        required=True,
    )
    parser.add_argument("--profile", required=True)
    args = parser.parse_args()
    sign(
        args.app.resolve(),
        args.output.absolute(),
        identity=args.identity,
        profile=args.profile,
    )
