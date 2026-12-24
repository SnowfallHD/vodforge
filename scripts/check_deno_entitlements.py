"""Run a build's Deno under the signed app's rules, before anything is signed.

The build machine has no Developer ID, so an unsigned app's smoke test says
nothing about the hardened runtime. This signs a private copy of Deno ad hoc with
the entitlements the release uses and runs a script on both architectures.
"""

from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.sign_universal_macos import DENO_ENTITLEMENTS, check_deno_executes

# Ad hoc signatures have no team, so a Deno that brings its own libraries could not
# load them. The release does not need this: one Developer ID signs all of them. It
# also relaxes the rule under test on Intel, so only grant it where it is needed.
AD_HOC_LIBRARIES = {"com.apple.security.cs.disable-library-validation": True}


def check(deno: Path, *, entitlements=DENO_ENTITLEMENTS, run=None) -> None:
    run = run or (lambda args: subprocess.check_output(args, text=True))
    sign = ["/usr/bin/codesign", "--force", "--sign", "-"]
    for arch in ("arm64", "x86_64"):
        with tempfile.TemporaryDirectory(prefix="vodforge-deno-") as directory:
            folder = Path(directory)
            copy = folder / "deno"
            run(["/usr/bin/lipo", str(deno), "-thin", arch, "-output", str(copy)])
            granted = dict(entitlements)
            if "@rpath/" in run(["/usr/bin/otool", "-L", str(copy)]):
                granted |= AD_HOC_LIBRARIES
                for library in deno.parent.glob("*.dylib"):
                    run([*sign, str(shutil.copy2(library, folder))])
            plist = folder / "entitlements.plist"
            plist.write_bytes(plistlib.dumps(granted))
            run(
                [*sign, "--options", "runtime", "--entitlements", str(plist), str(copy)]
            )
            check_deno_executes(copy, run, architectures=[arch])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deno", type=Path)
    check(parser.parse_args().deno)
    print("Deno runs JavaScript on both architectures under the signed app's rules")


if __name__ == "__main__":
    main()
