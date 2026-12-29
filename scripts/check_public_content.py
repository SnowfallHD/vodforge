"""Review Git objects without opening files from the working tree or fetching URLs."""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import shlex
import subprocess
import sys
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

MEDIA_REVIEW = "engineering-quality/reviewed-media.txt"
MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".icns", ".mp4"}
PRIVATE_PATH = re.compile(
    r"(?:^|/)(?:\.env(?!\.example$)(?:rc|\..*)?|\.netrc|_netrc|\.npmrc|\.pypirc|"
    r"\.ssh|\.aws|\.gnupg|\.wrangler|\.venv|\.vscode|\.idea|\.DS_Store|Thumbs\.db|"
    r"__pycache__|node_modules|vendor|build|dist|logs?|\.vodforge|\.worktrees|"
    r"notes|agents\.md|design-qa\.md|batch-url-failures\.txt|(?:[\w.-]+[.-])?cookies?(?:\.txt|\.json)?|"
    r"(?:private|internal|agent|session|operator)[_-](?:notes|handoff|journal|transcript|runbook|worklog|session)(?:[._-].*)?|"
    r"\.?(?:credentials|secrets?)(?:\.\w+)?|service[-_]account.*\.json|"
    r"(?:download-history|installation|settings|auth|storage[-_]?state|history)\.json|"
    r"id_(?:rsa|ecdsa|ed25519|dsa)|release-receipt\.(?:md|json)|\.runs|candidates)"
    r"(?:/|$)|^engineering-quality/reports/(?!README\.md$)|"
    r"\.(?:key|pem|der|p12|pfx|jks|p8|keychain(?:-db)?|keystore|mobileprovision|kdbx|log|sqlite3?|db|"
    r"har|dmp|crash|pcap|trace|zip|7z|tar|tgz|gz|rar|dmg|pkg|exe|dll|dylib|whl|pyc)$",
    re.IGNORECASE,
)
# Keep rules independent of local account names. Examples use reserved domains.
RULES = {
    "home path": r"/(?:users|home)/(?!(?:private|example(?:user)?|test|viewer|"
    r"qa|fictional|alice|person)(?![\w.-]))[\w.-]+",
    "local scratch path": r"/(?:private/)?var/fol(?:ders|\.{3}\w*)/[^/\s]+/|pytest-of-[\w.-]+/",
    "local host": r"\b(?!threading[.]local\b|vodforge[.]local\b)[\w-]{2,63}\.(?:local|lan|internal)\b",
    "private network": r"(?<![\d.])(?!10\.0\.0\.0\b)(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))"
    r"\.\d{1,3}\.\d{1,3}(?![.\d])",
    "contact address": r"(?<![\w.+-])(?!git@github\.com\b|SetEnvironmentVariableW@kernel32\.dll\b)[\w.+%-]{1,64}@"
    r"(?!(?:[\w-]+\.)*(?:example\.(?:org|net|com)|invalid|test|example|users\.noreply\.github\.com)\b)"
    r"(?:[\w-]{1,63}\.)+[a-z]{2,24}\b",
    "private key": r"-----begin (?:[a-z0-9 ]+ )?private key(?: block)?-----",
    "credential": r"\b(?:gh[pousr]_[a-z0-9]{25,}|github_pat_[a-z0-9_]{30,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{33,}|xox[baprs]-[\w-]{10,}|"
    r"(?:sk|rk)_(?:live|test)_[\w-]{12,}|sk-(?:proj-)?[\w-]{20,}|phx_[\w-]{20,}|"
    r"eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,})",
    "authorization header": r"\bauthorization['\"]?\s*[:=]\s*['\"]?(?:bearer|basic)\s+[\w+/=.-]{6,}",
    "browser session": r"\b(?:set-)?cookie['\"]?\s*[:=]\s*['\"]?[\w.-]+=[\w%+/.=-]{8,}",
    "credential assignment": r"(?<![a-z\d])(?:password|passwd|api[_-]?key|secret(?:[_-]?key)?|"
    r"access[_-]?key|accountkey|token|webhook[_-]?secret)['\"]?\s*[:=]\s*"
    r"(?:['\"][\w.+/@!=:-]{6,}['\"]|[\w+/-]{12,}(?=\s|$|[&;,]))",
    "signed or private link": r"[?&#](?:x-amz-signature|x-goog-signature|access_token|sig(?:nature)?|token|key)="
    r"[\w%+/-]{12,}|https?://(?:hooks\.slack\.com/services|discord(?:app)?\.com/api/webhooks)/[\w/-]+",
    "credentials in URL": r"\b[a-z][a-z0-9+.-]{1,20}://(?!git@github\.com\b)[^/\s:@]+(?::[^/\s@]+)?@",
    "cookie export": r"^# Netscape HTTP Cookie File|^[.\w-]+\t(?:TRUE|FALSE)\t/[^\t]*\t(?:TRUE|FALSE)\t\d+\t",
    "uninspected Git LFS pointer": r"^version https://git-lfs\.github\.com/spec/v1$",
    "private work record": r"(?m:^#*\s*(?:private (?:handoff|runbook|release notes)|"
    r"internal (?:handoff|runbook)|agent instructions|session transcript)\b)|"
    r"/tmp/[\w-]+-20\d{6}/|\b(?:build/(?:release-\d+\.\d+|[\w-]+-20\d{6}|workflow-evidence/)|"
    r"github\.com/[\w.-]+/notes(?:/|\b))",
}
CHECKS = [
    (label, re.compile(pattern, re.IGNORECASE | re.MULTILINE))
    for label, pattern in RULES.items()
]
OID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
SCRIPT = "scripts/check_public_content.py"
GUIDE_SUFFIXES = {".md", ".mdx", ".rst", ".adoc"}
INTERNAL_GUIDE = re.compile(
    r"^#{1,6}\s+(?:maintainer|private|internal|agent|session|operator|owner)\s+"
    r"(?:notes|journal|handoff|transcript|approval|instructions|runbook)\b|"
    r"\b(?:the owner (?:asked|requested|approved)|next agent should|"
    r"waiting for (?:owner|publication) approval|not for (?:public|external) distribution|"
    r"private (?:branch|prototype|successor)|user[- ]approved (?:fallback|change)|"
    r"(?:publication|release) approval (?:pending|granted)|pid[ :=]*[1-9][0-9]{2,8})\b|"
    r"\b(?:production|preview|staging)[ _-](?:account|database|project)[ _-]id\s*[:=]\s*[\w-]{8,}",
    re.IGNORECASE | re.MULTILINE,
)
MARKDOWN_LINK = re.compile(r"\]\((?:<([^>\n]+)>|([^\s)]+))(?:\s+\"[^\"]*\")?\)")
CARD = re.compile(r"(?<![\w-])(?<!\d\.)\d(?:[ \t\u2010-\u2013-]?\d){12,18}(?![\w-])")


class ReviewError(Exception):
    """A safe diagnostic. Never include Git output or matching private text."""


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout


def private_terms(root: Path) -> list[str]:
    config = subprocess.run(
        ["git", "config", "--local", "--get", "vodforge.privateTermsFile"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if config.returncode == 1:
        return []
    path = Path(os.fsdecode(config.stdout).rstrip("\r\n"))
    if (
        config.returncode
        or not path.is_absolute()
        or path.resolve().is_relative_to(root.resolve())
    ):
        raise ReviewError("The private review list must be outside the checkout.")
    terms = [
        normalize(word.strip()).casefold()
        for word in path.read_text(encoding="utf-8").splitlines()
        if word.strip() and not word.lstrip().startswith("#")
    ]
    if not terms or "guide:" in terms:
        raise ReviewError("The configured private review list is empty.")
    return terms


def normalize(value: str) -> str:
    if "%" in value:
        value = unquote(value)
    return (
        unicodedata.normalize("NFKC", value)
        .replace('\\"', '"')
        .replace("\\\\", "/")
        .replace("\\", "/")
    )


def private_match(text: str, terms: list[str], *, guide: bool = False) -> int | None:
    folded = text.casefold()
    for word in terms:
        if word.startswith("guide:"):
            if not guide:
                continue
            word = word.removeprefix("guide:").strip()
        if word in folded and (
            m := re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", folded)
        ):
            return folded.count("\n", 0, m.start()) + 1
    return None


def payment_card_line(text: str) -> int | None:
    """Flag plausible full card numbers. Never include any digits in a diagnostic."""
    for match in CARD.finditer(text):
        context = text[max(0, match.start() - 48) : match.start()]
        if re.search(
            r"\b(?:card|pan)(?:[ _-]?(?:number|no))?['\":= #]*$", context, re.IGNORECASE
        ):
            return text.count("\n", 0, match.start()) + 1
        digits = [int(c) for c in reversed(match[0]) if c.isdecimal()]
        if len(set(digits)) == 1:
            continue
        # Luhn check, counting from the rightmost check digit.
        total = sum(digits[::2]) + sum(
            2 * d if d < 5 else 2 * d - 9 for d in digits[1::2]
        )
        if total % 10 == 0:
            return text.count("\n", 0, match.start()) + 1
    return None


# Redaction and URL-rejection tests deliberately include these literal canaries.
# An additional value on the same line must still be examined.
def example(match: re.Match[str], source: str) -> bool:
    value = match[0]
    if value.lower() in {
        "ssh://git" + "@",  # Public SSH remote syntax in the repository parser.
        "token=telemetry_token",
        'token": window_token',
        'token": test_window_token',
        "token=window_token",
        "token=window_title_token",
    }:
        return True
    if not source.startswith(("tests/", "engineering-quality/")):
        return False
    return bool(
        re.fullmatch(
            r"/Users[/](?:secret|private\.mp4)|n[@]pytest\.mark\.parametrize|(?:pass|password|secret)@(?:www\.youtube\.com|youtube\.com|youtu\.be|i\.ytimg\.com)|"
            r"token@github\.com|user@yt3\.googleusercontent\.com|https?://(?:name:password|user(?::(?:PRIVATE|pass|password|secret))?|token|www\.youtube\.com)@|"
            r"[?&](?:sig=private-fixture|token=TOPSECRET-HARNESS-CANARY|access_token=PRIVATE_TOKEN)|"
            r'Authorization(?:"\s*:\s*"|: )Bearer private(?:-test-value|-secret)?|'
            r"""(?:token|TOKEN|password|secret)["']?\s*[:=]\s*["'](?:must-not-persist|VFQ-(?:[0-9a-f]{12}|wrong)-L[12]|"""
            r"""test-token|secret|TOPSECRET-HARNESS-CANARY|PRIVATE|VFQ-one|window-|a{32}|b{32}|foreign)["']""",
            value,
        )
    )


def findings(
    value: str, terms: list[str], source: str = ""
) -> Iterator[tuple[str, int]]:
    text = normalize(value)
    for label, check in CHECKS:
        for match in check.finditer(text):
            if example(match, source):
                continue
            yield label, text.count("\n", 0, match.start()) + 1
            break
    if line := payment_card_line(text):
        yield "possible payment card", line
    guide = (
        Path(source).suffix.lower() in GUIDE_SUFFIXES
        or source.startswith("commit ")
        or source == "tag message"
    )
    if guide and (note := INTERNAL_GUIDE.search(text)):
        yield (
            "internal material in a public guide",
            text.count("\n", 0, note.start()) + 1,
        )
    if terms and (line := private_match(text, terms, guide=guide)):
        yield "private review term", line


def broken_link(source: str, text: str, paths: set[str]) -> int | None:
    """Resolve local inline Markdown links against Git, including case on Windows."""
    for link in MARKDOWN_LINK.finditer(text):
        target = link[1] or link[2]
        if target.startswith(("https://", "http://", "mailto:", "#")):
            continue
        path = unquote(target.split("#", 1)[0].split("?", 1)[0]).rstrip("/")
        destination = posixpath.normpath(
            posixpath.join(posixpath.dirname(source), path)
        )
        if destination not in paths and not any(
            p.startswith(destination + "/") for p in paths
        ):
            return text.count("\n", 0, link.start()) + 1
    return None


def tree(root: Path, revision: str) -> dict[str, tuple[str, str]]:
    listing = git(root, "ls-tree", "-rz", "--full-tree", revision)
    result = {}
    for row in listing.split(b"\0")[:-1]:
        info, name = row.split(b"\t", 1)
        mode, _, oid = info.decode("ascii").split()
        result[name.decode("utf-8")] = mode, oid
    return result


def blobs(root: Path, items: list[tuple[str, str]]) -> Iterator[tuple[str, bytes]]:
    """Read stored bytes once, without checkout filters, links or text conversions."""
    if not items:
        return
    with subprocess.Popen(
        ["git", "--no-replace-objects", "cat-file", "--batch"],
        cwd=root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        assert proc.stdin and proc.stdout
        for name, oid in items:
            proc.stdin.write(oid.encode("ascii") + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]:
                raise ReviewError("Cannot read a tracked blob.")
            size = int(header[2])
            if size > 16 * 1024 * 1024:
                raise ReviewError(
                    "Unreviewed file over 16 MiB. Inspect large files locally."
                )
            data = proc.stdout.read(size)
            if len(data) != size or proc.stdout.read(1) != b"\n":
                raise ReviewError("Incomplete Git object. Review did not finish.")
            yield name, data
        proc.stdin.close()
        if proc.wait(timeout=10):
            raise ReviewError("Git could not finish reading the snapshot.")


class Review:
    def __init__(self, root: Path):
        self.root = root
        self.terms = private_terms(root)
        self.issues: list[str] = []
        self.seen: set[tuple[str, str, str]] = set()

    def text(self, label: str, data: bytes, *, oid: str = "") -> None:
        try:
            if b"\0" in data:
                raise ValueError
            value = data.decode("utf-8-sig")
        except ValueError:
            self.issues.append(f"{label}: unexpected binary or non-UTF-8 content")
            return
        # Keep the existing copyright attribution. Check every edit to it.
        copyright = (
            label == "LICENSE" and oid == "2bfb38deeae7849793c84ab99b48d32a0dbce9a5"
        )
        for reason, line in findings(value, [] if copyright else self.terms, label):
            self.issues.append(f"{label}:{line}: {reason}")

    def snapshot(
        self, revision: str, previous: str | None = None, *, staged: bool = False
    ) -> None:
        files = tree(self.root, revision)
        before = tree(self.root, previous) if previous else {}
        media = {
            name: oid
            for name, (_, oid) in files.items()
            if name.startswith("assets/") and Path(name).suffix.lower() in MEDIA
        }
        review = files.get(MEDIA_REVIEW)
        expected = "".join(f"{oid}  {name}\n" for name, oid in sorted(media.items()))
        if (
            review
            and git(self.root, "cat-file", "blob", review[1]) != expected.encode()
        ) or (not review and media):
            self.issues.append(
                f"{MEDIA_REVIEW}: review every changed media file and its metadata"
            )
        pending = []
        paths = set(files)
        for i, (name, (mode, oid)) in enumerate(files.items(), 1):
            # A rename or deletion can break a link in an unchanged guide.
            if before.get(name) == (mode, oid) and not (
                staged and Path(name).suffix.lower() in GUIDE_SUFFIXES
            ):
                continue
            if (name, mode, oid) in self.seen:
                continue
            self.seen.add((name, mode, oid))
            if not name.isprintable() or next(findings(name, self.terms), None):
                self.issues.append(f"Git entry {i}: sensitive or unsafe filename")
            elif mode not in {"100644", "100755"}:
                self.issues.append(f"{name}: links and submodules require review")
            elif PRIVATE_PATH.search(name):
                self.issues.append(f"Git entry {i}: private or generated file")
            elif name not in media:
                pending.append((name, oid))
        for name, data in blobs(self.root, pending):
            self.text(name, data, oid=files[name][1])
            if (
                (staged or not previous)
                and name.lower().endswith((".md", ".mdx"))
                and (line := broken_link(name, data.decode("utf-8", "replace"), paths))
            ):
                self.issues.append(
                    f"{name}:{line}: link outside the tracked project or missing target"
                )

    def identity(self, data: bytes) -> None:
        if self.terms and private_match(normalize(data.decode("utf-8")), self.terms):
            self.issues.append(
                "Private Git identity. Review the author and committer settings."
            )

    def commit(self, oid: str, *, complete: bool) -> None:
        info = git(self.root, "cat-file", "commit", oid)
        header, message = info.split(b"\n\n", 1)
        parents = [
            line[7:].decode("ascii")
            for line in header.splitlines()
            if line.startswith(b"parent ")
        ]
        for line in header.splitlines():
            if line.startswith((b"author ", b"committer ")):
                self.identity(line)
        self.text(f"commit {oid[:10]}", message)
        self.snapshot(oid, None if complete or not parents else parents[0])

    def commits(
        self, head: str, base: str | None = None, *, remote: str | None = None
    ) -> None:
        if not OID.fullmatch(head) or (base and not OID.fullmatch(base)):
            raise ReviewError("Expected a full commit ID.")
        self.commit(head, complete=True)
        if base and base.strip("0"):
            boundary = ["^" + base]
        elif remote:
            if remote not in git(self.root, "remote").decode().splitlines():
                raise ReviewError(
                    "Push through a configured remote so outgoing history can be identified."
                )
            boundary = ["--not", "--remotes=" + remote]
        else:
            return
        for oid in (
            git(self.root, "rev-list", head, *boundary).decode("ascii").splitlines()
        ):
            if oid != head:
                self.commit(oid, complete=False)

    def staged(self) -> None:
        for field in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
            self.identity(git(self.root, "var", field))
        staged = git(self.root, "write-tree").decode("ascii").strip()
        head = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", "HEAD"],
            cwd=self.root,
            capture_output=True,
            check=False,
        )
        if head.returncode not in (0, 1):
            raise ReviewError("Cannot resolve the index base.")
        self.snapshot(staged, head.stdout.decode("ascii").strip() or None, staged=True)

    def outgoing(self, remote: str, lines: list[str]) -> None:
        for line in lines:
            _, local, ref, old = line.split()
            if not OID.fullmatch(local) or not OID.fullmatch(old):
                raise ReviewError("Invalid push record.")
            if not local.strip("0"):
                continue  # Deletion introduces no content.
            self.text("destination ref", ref.encode())
            while git(self.root, "cat-file", "-t", local).strip() == b"tag":
                tag = git(self.root, "cat-file", "tag", local)
                header, message = tag.split(b"\n\n", 1)
                self.identity(header)
                self.text("tag message", message)
                local = header.splitlines()[0].removeprefix(b"object ").decode("ascii")
                if not OID.fullmatch(local):
                    raise ReviewError("Invalid tag target.")
            self.commits(local, old, remote=remote)


HOOKS = {
    "pre-commit": "--staged",
    "pre-merge-commit": "--staged",
    "pre-applypatch": "--staged",
    "commit-msg": '--message "$1"',
    "applypatch-msg": '--message "$1"',
    "pre-push": '--pre-push "$1"',
}
MARKER = "#!/bin/sh\n# VODForge public content check\n"


def install(root: Path) -> None:
    custom = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if custom.returncode != 1:
        raise ReviewError(
            "Custom hooks path. Integrate the checks with the existing hooks."
        )
    folder = Path(
        os.fsdecode(
            git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks")
        ).rstrip("\r\n")
    )
    if folder.is_symlink():
        raise ReviewError("Refusing to replace a linked hooks directory.")
    folder.mkdir(exist_ok=True)
    for name in HOOKS:
        dest = folder / name
        if dest.is_symlink() or (
            dest.exists() and not dest.read_bytes().startswith(MARKER.encode())
        ):
            raise ReviewError(
                f"Existing {name} hook. Keep it and integrate the checks manually."
            )
    # A checkout of another branch must never silently change the code Git executes.
    digest = (
        git(root, "hash-object", "--no-filters", "--", SCRIPT).decode("ascii").strip()
    )
    python = shlex.quote(Path(sys.executable).as_posix())
    guard = (
        f'if [ "$(git hash-object --no-filters -- {SCRIPT} 2>/dev/null)" != "{digest}" ]; then\n'
        f"  echo 'Review the updated checker and run python {SCRIPT} --install-hooks again.' >&2\n"
        "  exit 1\nfi\n"
    )
    if private_terms(root):
        guard += (
            "if ! git config --local --get vodforge.privateTermsFile >/dev/null; then\n"
            "  echo 'Restore the private review list setting before continuing.' >&2\n"
            "  exit 1\nfi\n"
        )
    for name, mode in HOOKS.items():
        dest = folder / name
        dest.write_text(
            MARKER + guard + f"exec {python} -I -B {SCRIPT} {mode}\n",
            encoding="utf-8",
            newline="\n",
        )
        dest.chmod(0o755)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--staged",
        action="store_true",
        help="Review staged changes and all staged guides.",
    )
    group.add_argument("--message", type=Path, help="Check a proposed commit message.")
    group.add_argument(
        "--pre-push",
        metavar="REMOTE",
        help="Read outgoing refs from Git on standard input.",
    )
    group.add_argument(
        "--commit", metavar="REV", help="Review a commit and its complete tree."
    )
    group.add_argument(
        "--install-hooks",
        action="store_true",
        help="Install local hooks after reviewing this script.",
    )
    parser.add_argument(
        "--since",
        metavar="BASE",
        help="With --commit, also check intermediate commits after BASE.",
    )
    args = parser.parse_args(argv)
    if args.since is not None and not args.commit:
        parser.error("--since requires --commit")
    try:
        root = Path(
            os.fsdecode(git(Path.cwd(), "rev-parse", "--show-toplevel")).rstrip("\r\n")
        )
        review = Review(root)
        if args.install_hooks:
            install(root)
            print("Installed public content checks in this checkout.")
            return 0
        if args.staged:
            review.staged()
        elif args.message:
            review.text("commit message", args.message.read_bytes())
        elif args.pre_push:
            review.outgoing(args.pre_push, sys.stdin.readlines())
        else:

            def resolve(rev: str) -> str:
                return (
                    git(
                        root,
                        "rev-parse",
                        "--verify",
                        "--end-of-options",
                        rev + "^{commit}",
                    )
                    .decode("ascii")
                    .strip()
                )

            review.commits(
                resolve(args.commit), resolve(args.since) if args.since else None
            )
    except ReviewError as exc:
        print(f"Public content review stopped. {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, subprocess.SubprocessError):
        print(
            "Public content review incomplete. Check Git objects, history and local settings.",
            file=sys.stderr,
        )
        return 2
    if review.issues:
        print(
            "Public content review blocked. Inspect locally before sharing.",
            file=sys.stderr,
        )
        for issue in review.issues[:30]:
            print(f"  {issue}", file=sys.stderr)
        return 1
    if args.commit:
        print(f"Public content checks passed for {len(review.seen)} file versions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
