"""Use synthetic markers. Never put a usable credential in a test."""

from __future__ import annotations

import subprocess

import pytest

from scripts import check_public_content as check


def token():
    return "gh" + "p_" + "x" * 36


@pytest.mark.parametrize(
    "text,reason",
    [
        (token(), "credential"),
        ("----" + "-BEGIN PRIVATE KEY-----", "private key"),
        ("api_key = " + '"sample-value-123"', "credential assignment"),
        ("Authorization: Bearer " + "sample-value-123", "authorization header"),
        ("https://sample:" + "value@service.test", "credentials in URL"),
        ("https://service.test/path?sig=" + "x" * 32, "signed or private link"),
        ("# Netscape " + "HTTP Cookie File", "cookie export"),
        ("/Users/" + "sample-account/Documents", "home path"),
        (r"C:\\Users" + r"\\sample-account\\Documents", "home path"),
        ("file:///%55sers" + "/sample-account/Documents", "home path"),
        ("/private/var/fol..." + "xx/unique/T/pytest/", "local scratch path"),
        ('hostname="' + "sample-host" + '.local"', "local host"),
        ("192.168." + "55.11", "private network"),
        ("contact" + "@service.org", "contact address"),
        ("# Private " + "handoff", "private work record"),
        ("build/" + "release-2.0.1/report.json", "private work record"),
        ("SAMPLE" + "-name", "private review term"),
    ],
)
def test_text_classes_and_line_numbers(text, reason):
    assert (reason, 2) in list(check.findings("public\n" + text, ["sample-name"]))


def test_examples_cannot_exempt_the_rest_of_a_test():
    safe = "qa@example.com " + "https://user:pass" + "@youtube.com"
    assert not list(check.findings(safe, [], "tests/example.py"))
    assert list(check.findings(safe, [], "docs/example.md"))
    real = " https://account:" + "a-secret-value@service.test"
    assert ("credentials in URL", 1) in list(
        check.findings(safe + real, [], "tests/example.py")
    )


@pytest.mark.parametrize(
    "name",
    [
        ".env.production",
        ".ssh/id_ed25519",
        "log/latest.log",
        "notes/review.md",
        "nested/AGENTS.md",
        "diagnostics.har",
        "tmp/keys.p12",
        "sample.COOKIES.TXT",
        "cache.sqlite3",
        "media.zip",
        "build/test.md",
        "docs/operator-notes.md",
        "agent-session-123.txt",
        "local/internal-handoff.md",
    ],
)
def test_private_paths_even_when_forced_into_git(name):
    assert check.PRIVATE_PATH.search(name)
    assert not check.PRIVATE_PATH.search(".env.example")


@pytest.fixture
def review(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "private_terms", lambda _: ["private-person"])
    return check.Review(tmp_path)


def test_reviewed_media_is_bound_to_exact_path_and_blob(review, monkeypatch):
    oid = "1" * 40
    name = "assets/test.png"
    files = {name: ("100644", oid), check.MEDIA_REVIEW: ("100644", "2" * 40)}
    manifest = f"{oid}  {name}\n".encode()
    monkeypatch.setattr(check, "tree", lambda *_: files)
    monkeypatch.setattr(check, "git", lambda *_: manifest)
    monkeypatch.setattr(check, "blobs", lambda *_: [(check.MEDIA_REVIEW, manifest)])
    review.snapshot("HEAD")
    assert not review.issues
    files[name] = ("100644", "3" * 40)
    review.snapshot("HEAD")
    assert len(review.issues) == 1
    files["assets/changed.png"] = ("100644", oid)
    del files[name]
    review.snapshot("HEAD")
    assert len(review.issues) == 2


@pytest.mark.parametrize("name", ["tests/fixtures/test.key", "example.pem", "dev.der"])
def test_key_material_has_no_fixture_exception(review, monkeypatch, name):
    files = {name: ("100644", "0" * 40)}
    monkeypatch.setattr(check, "tree", lambda *_: files)
    review.snapshot("HEAD")
    assert len(review.issues) == 1


def test_sensitive_names_messages_and_identifiers_are_never_echoed(review, monkeypatch):
    files = {
        "private-person.md": ("100644", "1" * 40),
        "link": ("120000", "2" * 40),
        "hidden": ("160000", "3" * 40),
    }
    monkeypatch.setattr(check, "tree", lambda *_: files)
    review.snapshot("HEAD")
    review.text("commit message", token().encode())
    review.text("content", b"binary\x00data")
    review.identity(b"Private-Person <qa@example.org>")
    assert len(review.issues) == 6
    diagnostics = "\n".join(review.issues).lower()
    assert "private-person" not in diagnostics and token() not in diagnostics


def test_range_includes_deleted_files_and_earlier_messages(review, monkeypatch):
    first, middle, head = "1" * 40, "2" * 40, "3" * 40
    snapshots = {first: {}, middle: {"forgotten": ("100644", "a" * 40)}, head: {}}

    def command(root, *args):
        if args[0] == "rev-list":
            assert args[1:] == (head, "^" + first)
            return f"{head}\n{middle}\n".encode()
        assert args[:2] == ("cat-file", "commit")
        if args[-1] == middle:
            return f"parent {first}\n\n{token()}".encode()
        return f"parent {middle}\n\nReview".encode()

    monkeypatch.setattr(check, "git", command)
    monkeypatch.setattr(check, "tree", lambda root, rev: snapshots[rev])
    monkeypatch.setattr(
        check,
        "blobs",
        lambda root, items: [(name, token().encode()) for name, _ in items],
    )
    review.commits(head, first)
    assert len(review.issues) == 2
    assert all("credential" in line for line in review.issues)


def test_private_list_must_be_available_and_outside_checkout(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    path = tmp_path / "terms.txt"
    monkeypatch.setattr(
        check.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a, 0, str(path).encode()),
    )
    with pytest.raises(OSError):
        check.private_terms(repo)
    path.write_text("# comment\n", encoding="utf-8")
    with pytest.raises(check.ReviewError):
        check.private_terms(repo)
    path.write_text("# comment\nSample\n", encoding="utf-8")
    assert check.private_terms(repo) == ["sample"]
    with pytest.raises(check.ReviewError):
        check.private_terms(tmp_path)


def test_installer_preserves_existing_hooks_and_custom_hook_directory(
    tmp_path, monkeypatch
):
    directory = tmp_path / "hooks"
    directory.mkdir()
    path = directory / "pre-push"
    path.write_text("original")
    monkeypatch.setattr(check, "git", lambda *_: str(directory).encode())
    monkeypatch.setattr(
        check.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 1)
    )
    with pytest.raises(check.ReviewError, match="Existing pre-push"):
        check.install(tmp_path)
    assert list(directory.iterdir()) == [path]
    assert path.read_text() == "original"
    monkeypatch.setattr(
        check.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0)
    )
    with pytest.raises(check.ReviewError, match="Custom hooks"):
        check.install(tmp_path)


def test_staged_snapshot_uses_active_index_and_both_git_identities(review, monkeypatch):
    from pathlib import Path

    # Working tree bytes differ from the staged version of this file.
    (review.root / "example.md").write_text("clean")
    head, staged = "1" * 40, "2" * 40
    monkeypatch.setattr(
        check.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, head.encode()),
    )
    identities = []

    def command(root: Path, *args):
        assert root == review.root
        if args[0] == "var":
            identities.append(args[1])
            return b"Public <qa@example.org>"
        assert args == ("write-tree",)
        return staged.encode()

    files = {
        head: {"unchanged": ("100644", "a" * 40)},
        staged: {"unchanged": ("100644", "a" * 40), "example.md": ("100644", "b" * 40)},
    }
    monkeypatch.setattr(check, "git", command)
    monkeypatch.setattr(check, "tree", lambda root, rev: files[rev])
    monkeypatch.setattr(
        check,
        "blobs",
        lambda root, items: [(name, token().encode()) for name, _ in items],
    )
    review.staged()
    assert identities == ["GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"]
    assert review.issues == ["example.md:1: credential"]


def test_outgoing_ref_checks_messages_and_rejects_invalid_records(review, monkeypatch):
    zeros = "0" * 40
    tag, commit = "1" * 40, "2" * 40

    def command(root, *args):
        if args == ("cat-file", "tag", tag):
            return f"object {commit}\ntype commit\n\n{token()}".encode()
        assert args[:2] == ("cat-file", "-t")
        return b"tag" if args[-1] == tag else b"commit"

    checked = []
    monkeypatch.setattr(check, "git", command)
    monkeypatch.setattr(
        review, "commits", lambda head, old, remote: checked.append((head, old, remote))
    )
    review.outgoing(
        "origin",
        [
            f"refs/tags/v1 {tag} refs/tags/v1 {zeros}",
            f"(delete) {zeros} refs/heads/old {commit}",
        ],
    )
    assert checked == [(commit, zeros, "origin")]
    assert review.issues == ["tag message:1: credential"]
    with pytest.raises(check.ReviewError):
        review.outgoing("origin", [f"ref invalid ref {zeros}"])


@pytest.mark.parametrize(
    "source",
    [
        "Cookie: session_id=" + "x" * 18,
        "/home/" + "test-account/Documents",
        "https://example.org/#token=" + "x" * 18,
    ],
)
def test_additional_session_and_path_markers(source):
    assert list(check.findings(source, []))


@pytest.mark.parametrize("separator", ["", " ", "-", "\u2013", "\u00a0"])
def test_card_detection_preserves_line_number_and_redacts_value(review, separator):
    # Synthetic checksum fixture assembled in memory. No account or issuer.
    digits = "0" * 12 + "0018"
    value = separator.join(digits[i : i + 4] for i in range(0, len(digits), 4))
    review.text("README.md", ("Public\n" + value + "\n").encode())
    assert review.issues == ["README.md:2: possible payment card"]
    assert value not in review.issues[0]


def test_numeric_technical_fields_and_mistyped_card():
    digits = "0" * 12 + "0018"
    assert check.payment_card_line("elapsed = 0." + digits) is None
    assert check.payment_card_line("duration &lmt=" + digits) == 1
    assert check.payment_card_line("card = " + "0" * 16) == 1
    assert check.payment_card_line("counter: " + digits[:-1] + "3") is None
    assert check.payment_card_line("Card number: " + digits[:-1] + "3") == 1


@pytest.mark.parametrize(
    "text",
    [
        "# Session " + "journal",
        "The owner " + "requested a change",
        "Waiting for owner " + "approval",
        "Preview database ID = " + "sample-identifier",
        "Checked PID" + "12345",
        "A private " + "prototype",
    ],
)
def test_public_guides_exclude_operator_records(text):
    assert ("internal material in a public guide", 1) in list(
        check.findings(text, [], "docs/guide.md")
    )


def test_guide_only_terms_preserve_the_provider_implementation():
    words = ["guide:sample provider", "private-name"]
    text = "Connect to Sample Provider"
    assert list(check.findings(text, words, "CONTRIBUTING.md")) == [
        ("private review term", 1)
    ]
    for label in ("commit message", "commit 123abc", "tag message"):
        assert list(check.findings(text, words, label)) == [("private review term", 1)]
    assert not list(check.findings(text, words, "client.py"))
    assert list(check.findings("Private-Name", words, "client.py"))
    assert not list(check.findings("Run a compatible receiver.", words, "README.md"))


@pytest.mark.parametrize(
    "link",
    [
        "../README.md#setup",
        "Chapter%201.md",
        "<Chapter 1.md>",
        "../assets/",
        "#title",
        "https://example.com/docs",
        "mailto:help@example.com",
    ],
)
def test_local_links_use_repository_relative_paths(link):
    assert (
        check.broken_link(
            "docs/index.md",
            f"[Guide]({link})",
            {"README.md", "docs/Chapter 1.md", "assets/item.png"},
        )
        is None
    )


@pytest.mark.parametrize(
    "link",
    [
        "../readme.md",
        "../../private.md",
        "%2e%2e/%2e%2e/data",
        "../notes/setup.md",
        "file:///private.txt",
    ],
)
def test_private_or_untracked_link_is_not_a_public_instruction(link):
    assert (
        check.broken_link("docs/index.md", f"hello\n[Guide]({link})", {"README.md"})
        == 2
    )


def test_staged_deletion_rechecks_existing_guide_without_echoing_target(
    review, monkeypatch
):
    files = {"README.md": ("100644", "1" * 40)}
    before = {**files, "sample.md": ("100644", "2" * 40)}
    monkeypatch.setattr(
        check, "tree", lambda _, rev: files if rev == "index" else before
    )

    def read(_, items):
        assert items == [("README.md", "1" * 40)]
        return [("README.md", b"[Example](sample.md)")]

    monkeypatch.setattr(check, "blobs", read)
    review.snapshot("index", "HEAD", staged=True)
    assert review.issues == [
        "README.md:1: link outside the tracked project or missing target"
    ]
