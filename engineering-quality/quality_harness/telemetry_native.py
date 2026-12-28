"""Bind supplemental native observations to the tested package and preview installation."""

import ast
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath
from struct import unpack

from .receipt_composition import read_bound
from .source_identity import bound_source_files
from .telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER
from .util import sha256_file

# The scroll and redraw revision keeps the same Library routes, player controls,
# and event producers. The signed checks still require their actual outcomes.
_REVIEWED_SCROLL_RENDERERS = {
    # LibraryDetail.qml
    "65112534ec2c9a5fc6e86787809594f29c8506fdea3571d7dcc4e9007b607d1e": "7f5c917dc1e3e78b2d864f7db91ef2953448e4630df92251c97c16dc35dac028",
    # LibraryFolders.qml
    "b72006f2909d61735fff2051a7735adcc33c05a279d58c165752bdc54d87b34b": "cf9cc157135455e232931b038672d2cc5925b7d514d5b821c0043cee69c718e2",
    # LibraryFolderInspector.qml
    "d28cfc84c3dc0c61ac60e79777d7dae6d4e3fa70a12c8c1c6b48f5537dfbda22": "ce417efede48796b1650109fbdfe520df1ce9f09a302a71f61adafd6c0c1e074",
    # LibraryScene.qml
    "d2931294b61fc28c3e04e7781c75edc51cc9805c8cb3e3ac983b1f780329d565": "b38e4981d757da7ff13ac6ebb9126b6f840ac0d37acd0b016f19caae4dacd57d",
    # Main.qml
    "34016ce0f85f40cf73e9e99b40794cda1f88fd6e94f415e5d5e336c44e9ed716": "1fb9342a2eab153778306dc6dc33360c1677fed1242ebb34bb7dd70d75da953d",
    # PlayerScene.qml
    "27d8d47d7a752a0669811077a7d840951b99cd41d98d10caa8537f278ec0be00": "67a09bf98e0fa0d58ac605acfe8f1afba415177c30380e86d4084407c99ad899",
    # RunDeck.qml
    "084e6db5d287a34aafd043d85af2242aad1b01ea357ea7f8cdc6534543df5831": "70f9d2e75b8edc9389ab6b4d3ba3baefe52cfb41c5fe3a64b0cc899857404904",
    # WatchScene.qml
    "3731fac3cee22372695e6fc46706ea4835f205553320679aaa414f5f369078f2": "ed3bfcba9dda85ba2f9a190d7eaac736a321a2daba9ddac592b59ce86a88965d",
}


# A file check can now hand off to folder recovery, and the player, Library
# and Forge navigate to the same playlist. A saved channel opens the same
# picker, and its videos use the same admission. Bind shared controls, Settings,
# playback and the foreground recovery action to one revision. Older
# per-route checks still apply to unchanged files.
# This does not admit a runtime or satisfy a signed observation.
_COLLECTION_CONTROLS = (
    "yt_downloader/archive_relink.py",
    "yt_downloader/channel_review.py",
    "yt_downloader/download_error_presentation.py",
    "yt_downloader/library_annotations.py",
    "yt_downloader/library_media_recovery.py",
    "yt_downloader/library_scene_facts.py",
    "yt_downloader/library_verification.py",
    "yt_downloader/platforms/macos/header_items.m",
    "yt_downloader/playback_progress.py",
    "yt_downloader/playlist_review.py",
    "yt_downloader/playlist_selection.py",
    "yt_downloader/product_theme.py",
    "yt_downloader/qt_quick/AccentDialog.qml",
    "yt_downloader/qt_quick/ActionItem.qml",
    "yt_downloader/qt_quick/AnchoredPopup.qml",
    "yt_downloader/qt_quick/AppearanceSettings.qml",
    "yt_downloader/qt_quick/ApplicationMenuBar.qml",
    "yt_downloader/qt_quick/ArtworkImage.qml",
    "yt_downloader/qt_quick/CaptionTracks.qml",
    "yt_downloader/qt_quick/CardCaption.qml",
    "yt_downloader/qt_quick/ChannelShortcut.qml",
    "yt_downloader/qt_quick/ChannelTabs.qml",
    "yt_downloader/qt_quick/ChapterSeekTrack.qml",
    "yt_downloader/qt_quick/CollectionTargetDialog.qml",
    "yt_downloader/qt_quick/ColorModeSwitch.qml",
    "yt_downloader/qt_quick/CopyButton.qml",
    "yt_downloader/qt_quick/FileReviewDialog.qml",
    "yt_downloader/qt_quick/FloatingSurface.qml",
    "yt_downloader/qt_quick/LibraryDetail.qml",
    "yt_downloader/qt_quick/LibraryFolderInspector.qml",
    "yt_downloader/qt_quick/LibraryFolders.qml",
    "yt_downloader/qt_quick/LibraryScene.qml",
    "yt_downloader/qt_quick/LiquidSurface.qml",
    "yt_downloader/qt_quick/LiquidToolTip.qml",
    "yt_downloader/qt_quick/Main.qml",
    "yt_downloader/qt_quick/MediaCard.qml",
    "yt_downloader/qt_quick/MediaTime.qml",
    "yt_downloader/qt_quick/MiniPlayer.qml",
    "yt_downloader/qt_quick/NoteEditor.qml",
    "yt_downloader/qt_quick/OrganizeDialog.qml",
    "yt_downloader/qt_quick/OutputChoice.qml",
    "yt_downloader/qt_quick/OutputChoiceMenu.qml",
    "yt_downloader/qt_quick/OutputPathField.qml",
    "yt_downloader/qt_quick/PageScrollView.qml",
    "yt_downloader/qt_quick/PlayerOverlay.qml",
    "yt_downloader/qt_quick/PlayerScene.qml",
    "yt_downloader/qt_quick/PlayerThumbnailCard.qml",
    "yt_downloader/qt_quick/PlayerTrack.qml",
    "yt_downloader/qt_quick/PlaylistPicker.qml",
    "yt_downloader/qt_quick/PreferenceSwitch.qml",
    "yt_downloader/qt_quick/RelinkDialog.qml",
    "yt_downloader/qt_quick/RoundedViewport.qml",
    "yt_downloader/qt_quick/RunDeck.qml",
    "yt_downloader/qt_quick/RunDeckCard.qml",
    "yt_downloader/qt_quick/SceneIcon.qml",
    "yt_downloader/qt_quick/SettingsPanel.qml",
    "yt_downloader/qt_quick/StoneButton.qml",
    "yt_downloader/qt_quick/StoneField.qml",
    "yt_downloader/qt_quick/StonePopup.qml",
    "yt_downloader/qt_quick/SubtitleLanguageMenu.qml",
    "yt_downloader/qt_quick/TranscriptDialog.qml",
    "yt_downloader/qt_quick/WatchGroupCard.qml",
    "yt_downloader/qt_quick/WatchScene.qml",
    "yt_downloader/qt_quick/artwork.py",
    "yt_downloader/qt_quick/file_review.py",
    "yt_downloader/qt_quick/mac_toolbar_header.py",
    "yt_downloader/qt_quick/mac_windowing.py",
    "yt_downloader/qt_quick/metadata_preview.py",
    "yt_downloader/qt_quick/relink.py",
    "yt_downloader/qt_quick/scene_projection.py",
    "yt_downloader/qt_quick/subtitle_session.py",
    "yt_downloader/run_identity.py",
    "yt_downloader/visual_chrome.py",
    "yt_downloader/visual_materials.py",
    "yt_downloader/watch_library.py",
)
_COLLECTION_DIGEST = "2c6fd20d91b3fd32defd984f2166b99fc1671260485446c16ea86bba4b672ef3"

# Each original method group is replaced in full, including new delegates.
_COLLECTION_METHODS = {
    # reviewed_playback_handoff, Bridge
    "ec13fd0000a9634aef52c0584bd20181798f7e85d26472a080bc16af05d5eacb": (
        ("_owned_playback_sink",),
        "37bd03f33e439d0a0e6802c5a054b30be4940ba1930445fe25c9c36f81322463",
    ),
    # reviewed_catalog, Bridge
    "49581676d1f2a512203787aaa6093323e8af6a75d1bfd08eea0949f26420d905": (
        (
            "openSavedPlaylist",
            "navigateLibraryGroup",
            "setLibrarySort",
            "librarySort",
            "selectHome",
        ),
        "a8e4bbd1407fa738af8d7eb8b75084961b4055639f6fcd94373a64dfafc90f4a",
    ),
    # reviewed_file_browser, Bridge
    "2ab4089fbcc3c8af48845baaed8a28dee05cfadafa9475395a58d1189c3cb979": (
        (
            "_inspector_recovery_actions",
            "retryTerminal",
            "_admit_retry",
            "forgeActivity",
            "_retry_settings_for_job",
            "retryCaptions",
            "downloadSelectedIssue",
            "forgeSelection",
            "forgeSelectedFacts",
            "redownloadMissingTo",
            "_focus_admitted_run",
        ),
        "e749f3c88ddbfba0a2a6d67114885a0c7b34ea731a795ca9e772df4bf065716a",
    ),
    # reviewed_relink, Bridge
    "7d42273e27df89ba5898acfe3e478372413e86d91fcd51e609e5c37a8aca0b70": (
        (
            "_can_update_library_files",
            "_relink_started",
            "locateCheckedFolder",
            "_follow_relocated_owners",
            "rememberCheckedFiles",
            "_measurements_finished",
        ),
        "29e0cf512d9da26a3c97bcc316e97a1d725fed5a6b882085c61e06c6b0c91a89",
    ),
    # reviewed_duplicate, Bridge
    "bd47fc5233ff50ce5649ce818ce3c5a649bc24d7b857b27188750bc70661f9ca": (
        (
            "_forge_inputs",
            "submitThisVideo",
            "submitPlaylistChoices",
            "openPlaylistChoices",
            "openChannelChoices",
            "_open_choices",
            "_focus_admitted_run",
        ),
        "2650b6485d97b5f493450788ae81cefb46a206ab7a480f53cbf77fc4c91061c2",
    ),
    # reviewed_duplicate, DownloadRuntime
    "e993bc5d15d5172ad2e30665c51af8096f54c226ec6878ed55c0c863dc75c6f9": (
        (
            "prepare_job",
            "retry_terminal",
            "terminal_retry_source",
            "_validated_cookie_inputs",
        ),
        "c1ab68308cdfebe4f16c28e030c9618d9dd51e70ceba7e8f7c007d1967b332a8",
    ),
    # reviewed_annotation, Bridge
    "c70915dfbae4f673e7b03eb76013376f335039ef164ec4b9e184d4435997883a": (
        ("openAnnotation", "saveAnnotation", "_focus_admitted_run"),
        "c82c650ef7aac26c3280bd12f9e74f9a6f104dca0b7f0c9e342223be51ef8173",
    ),
    # reviewed_annotation, DownloadRuntime
    "2a8c1af36ec97da447d058fa5e3177f0c29b85b748b1267624fc51178217d8bd": (
        ("_publish_record", "_record_item_terminal", "_retire_replaced_playlist_issue"),
        "a5b85e9d854939aa1b255d527e9f532f2cf14119a5fde3d405822a21e4999856",
    ),
    # reviewed_visual_source, Bridge
    "dda464a8798470f0b4b66b617f166a5ecfb01bd1295fa0e6984cd7f34a77083f": (
        ("_covered_by_overlay", "isPointerOverItem"),
        "b2e51f668613c04de75f3c63a925385deb0260590734e86ee6cba66486c4f956",
    ),
}


def _collection_controls(source):
    files = source["manifest"]["files"]
    controls = {
        name: files.get(name, {}).get("sha256") for name in _COLLECTION_CONTROLS
    }
    data = json.dumps(controls, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest() == _COLLECTION_DIGEST


def reviewed_source_files(source, expected):
    files = source["manifest"]["files"]
    observed = {path: files.get(path, {}).get("sha256") for path in expected}
    scrolled = {
        path: _REVIEWED_SCROLL_RENDERERS.get(digest, digest)
        for path, digest in expected.items()
    }
    if "yt_downloader/qt_quick/FileReviewDialog.qml" not in files:
        return observed == expected or observed == scrolled
    return _collection_controls(source) and all(
        path in _COLLECTION_CONTROLS or observed[path] == scrolled[path]
        for path in expected
    )


def reviewed_qt_methods(source, names, expected_digest, *, root=None, runtime=False):
    """Verify the Qt slots covered by a native test, including their decorators."""
    if expected_digest in _COLLECTION_METHODS and _collection_controls(source):
        additional, expected_digest = _COLLECTION_METHODS[expected_digest]
        names = (*names, *additional)
    owner = "DownloadRuntime" if runtime else "Bridge"
    path = "yt_downloader/qt_quick/" + ("runtime.py" if runtime else "main.py")
    try:
        text = bound_source_files(
            root or Path(__file__).resolve().parents[2],
            source["manifest"],
            (path,),
            source.get("commit"),
        )[path]
        (owner_class,) = [
            n
            for n in ast.parse(text).body
            if isinstance(n, ast.ClassDef) and n.name == owner
        ]
    except (OSError, SyntaxError, ValueError):
        return False
    lines = text.splitlines()
    bodies = {}
    for node in owner_class.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            if node.name in bodies:
                return False
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
            bodies[node.name] = "\n".join(lines[start : node.end_lineno])
    if bodies.keys() != set(names):
        return False
    serialized = json.dumps(bodies, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(serialized).hexdigest() == expected_digest


def signed_capture(directory, name, digest):
    path = directory / (name + ".png")
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 32 * 1024 * 1024
    ):
        raise ValueError("Missing or invalid signed window capture")
    if sha256_file(path) != digest:
        raise ValueError("Signed window capture digest changed")
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError("Invalid signed window PNG")
    width, height = unpack(">II", header[16:])
    if not (
        320 <= width <= 8192 and 200 <= height <= 8192 and width * height <= 36_000_000
    ):
        raise ValueError("Invalid signed window image dimensions")
    return path


def new_preview_events(before, after, platform):
    """Read only additions to one enrolled QA installation on the requested platform."""
    for snapshot in (before, after):
        if (
            snapshot["worker"] != PREVIEW_WORKER
            or snapshot["database_id"] != PREVIEW_DATABASE_ID
            or snapshot["rows_written"] != 0
            or snapshot["clients"] != 1
            or len(snapshot["installations"]) != 1
            or snapshot["installations"][0]["install_id"] != snapshot["install_id"]
            or snapshot["installations"][0]["platform"] != platform
        ):
            raise ValueError(
                "Expected an enrolled installation on the isolated preview"
            )
    start, end = (datetime.fromisoformat(s["read_at"]) for s in (before, after))
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or before["install_id"] != after["install_id"]
        or start >= end
    ):
        raise ValueError("Preview readbacks must bracket one installation")
    first, last = ({r["event_id"]: r for r in s["events"]} for s in (before, after))
    if (
        len(first) != len(before["events"])
        or len(last) != len(after["events"])
        or any(last.get(k) != v for k, v in first.items())
    ):
        raise ValueError("Preview readback lost, changed or repeated an event")
    return [row for key, row in last.items() if key not in first]


def verified_native_cases(data, candidate, proof, cases, *, snapshot=None):
    source = candidate["source"]
    platform = data["platform"]
    if (
        platform == "macos"
        or candidate.get("artifact", {}).get("platform") == "windows"
    ) and proof["archive_sha256"] != candidate["immutable_archive"]["sha256"]:
        return None
    machine = {"windows": "win32", "macos": "darwin"}[platform]
    journey = data["packaged_e2e"]
    binding = journey["candidate_binding"]
    if snapshot is None:
        snapshot = data["update"]["after"]
    exe = journey["artifact_receipt"]["executable_sha256"]
    version = binding["candidate_version"]
    if not (
        binding["verified"] is True
        and binding["artifact_policy"] == "release"
        and proof["source_commit"]
        == source["commit"]
        == binding["source_commit"]
        == data["source_commit"]
        and proof["archive_sha256"] == binding["archive_sha256"]
        and proof["candidate"]["sha256"]
        == binding["receipt_sha256"]
        == journey["candidate_receipt_ref"]["sha256"]
        and proof["source_manifest_sha256"]
        == binding["source_manifest_sha256"]
        == source["manifest_sha256"]
        and proof["platform"] == platform
        and proof["install_id"] == snapshot["install_id"]
        and snapshot["database_id"] == PREVIEW_DATABASE_ID
        and snapshot["worker"] == PREVIEW_WORKER
        and snapshot["clients"] == 1
        and snapshot["rows_written"] == 0
        and journey["launches"]
        and all(
            x["verified"] is True and x["executable_sha256"] == exe
            for x in journey["launches"]
        )
    ):
        return None
    package = read_bound(proof["candidate"])
    if not (
        package["publish_eligible"] is True
        and package["verification"]["verified"] is True
        and package["artifact"]["signature_state"]
        == {"windows": "authenticode", "macos": "developer_id"}[platform]
        and package["source"]["commit"] == source["commit"]
        and package["source"]["manifest_sha256"] == source["manifest_sha256"]
        and package["artifact"]["executable_sha256"] == exe
        and package["candidate_id"] == binding["candidate_id"]
        and package["candidate_version"] == version
        and package["immutable_archive"]["sha256"] == binding["archive_sha256"]
    ):
        return None
    current = [
        r
        for r in snapshot["events"]
        if r.get("app_version") == version and r.get("platform") == platform
    ]
    checks = {}
    coverage = {}
    for case in cases:
        native = read_bound(proof[case]["native"])
        launch = read_bound(proof[case]["attestation"])
        start, end = (
            datetime.fromisoformat(native[key]) for key in ("started_at", "ended_at")
        )
        nonce = launch["session_nonce"]
        if not (
            native["passed"] is True
            and native["exit_code"] == 0
            and native["machine"] == machine
            and native["source"] == source["commit"]
            and native["executable_sha256"] == exe
            and native["install_id"] == snapshot["install_id"]
            and native["four_saved_hashes_preserved"] is True
            and native["consent_retained"] is True
            and native["pid"] == launch["pid"]
            and native["pid"] > 0
            and launch["renderer"] == "qt"
            and launch["app_version"] == version
            and launch["telemetry_preview"] is True
            and launch["telemetry_production"] is False
            and re.fullmatch("[0-9a-f]{32}", nonce)
            and native["fixture_id"] == "vfQ" + nonce[:8]
            and PureWindowsPath(native["attestation"]).name
            == "vodforge-e2e-attestation-" + nonce + ".json"
            and start
            <= datetime.fromisoformat(launch["recorded_at"])
            <= end
            <= datetime.fromisoformat(snapshot["read_at"])
        ):
            return None
        checks[case] = native
        coverage[case] = [
            r
            for r in current
            if r["event_name"] == "feature_used"
            and start <= datetime.fromisoformat(r["occurred_at"]) <= end
        ]
    return current, checks, coverage


def signed_clipboard_actions(data, candidate, proof):
    """Verify the actual copied values and the content-free counters on a signed QA desktop."""
    before, after = (read_bound(proof[key]) for key in ("before", "after"))
    new_ids = {
        e["event_id"] for e in new_preview_events(before, after, data["platform"])
    }
    verified = verified_native_cases(data, candidate, proof, ("copy",), snapshot=after)
    if verified is None:
        raise ValueError("Clipboard observation does not match the signed package")
    _, natives, events = verified
    native = natives["copy"]
    checks = native["copy_checks"]
    labels = {
        "Copy tags to clipboard": ("library", "personal_tags_copied"),
        "Copy displayed note to clipboard": ("library", "personal_note_copied"),
        "Copy original description": ("library", "source_description_copied"),
        "Copy source tags": ("library", "source_tags_copied"),
        "Copy thumbnail URL": ("library", "thumbnail_url_copied"),
        "Copy media path": ("archive", "location_copied"),
        "Player source URL": ("library", "youtube_url_copied"),
    }
    expected = proof["expected_value_hashes"]
    if (
        set(expected) != set(labels) | {"Copy saved location", "Copy source URL"}
        or len(set(expected.values())) != len(expected) - 1
        or expected["Copy source URL"] != expected["Player source URL"]
        or any(
            not re.fullmatch(r"[a-f0-9]{64}", digest)
            or checks[name]["matched_sha256"] != digest
            for name, digest in expected.items()
        )
        or checks["clipboard_after"]["empty"] is not True
        or not re.fullmatch(
            r"[a-f0-9]{64}", checks["all_values_verified"]["media_sha256"]
        )
        or datetime.fromisoformat(before["read_at"])
        > datetime.fromisoformat(native["started_at"])
    ):
        raise ValueError("Clipboard output or original QA state could not be verified")
    for label, pair in labels.items():
        read_at = datetime.fromisoformat(checks[label]["at"])
        matching = [
            e
            for e in events["copy"]
            if (e["feature"], e["action"]) == pair
            and e["event_id"] in new_ids
            and 0
            <= (read_at - datetime.fromisoformat(e["occurred_at"])).total_seconds()
            <= 5
        ]
        if len(matching) != 1 or json.loads(matching[0]["dimensions"]) != {}:
            raise ValueError("Missing, ambiguous or content-bearing clipboard event")
    return set(labels.values())


def _browser_trial(refs, choice, snapshot, data):
    native = read_bound(refs["native"])
    launch = read_bound(refs["attestation"])
    start, click, returned, end = (
        datetime.fromisoformat(native[key])
        for key in ("started", "pressed_at", "linkReturnedAt", "finished")
    )
    package = data["packaged_e2e"]
    if not (
        start
        <= datetime.fromisoformat(launch["recorded_at"])
        <= click
        <= returned
        <= end
        <= datetime.fromisoformat(snapshot["read_at"])
        and native["source"] == data["source_commit"]
        and native["install_id"] == snapshot["install_id"]
        and native["exe_sha256"] == package["artifact_receipt"]["executable_sha256"]
        and native["attestation_sha256"] == refs["attestation"]["sha256"]
        and native["pid"] == launch["pid"] > 0
        and launch["renderer"] == "qt"
        and launch["app_version"] == package["candidate_binding"]["candidate_version"]
        and launch["telemetry_preview"] is True
        and launch["telemetry_production"] is False
        and re.fullmatch("[0-9a-f]{32}", launch["session_nonce"])
        and native["consent"] == choice
        and native["pressed"][-2:] == ["Download page", "Close"]
        and all(
            native[key] is True
            for key in (
                "success",
                "userConsentControlUsed",
                "sameWindow",
                "verifiedFeed503",
                "browserRestricted",
                "browserPolicyRestored",
            )
        )
    ):
        raise ValueError("The signed button, consent or launch could not be verified")
    directory = Path(refs["native"]["path"]).parent
    for name, key in (
        ("before", "beforeImage"),
        ("after-link", "afterImage"),
        ("after-close", "closedImage"),
    ):
        signed_capture(directory, name, native[key])
    return native, launch["session_nonce"], click, returned


def signed_browser_refusal(data, candidate, proof):
    """Qualify a refused Windows shell handoff on a separate test installation."""
    from yt_downloader.telemetry_features import validate_dimensions

    granted, denied = (read_bound(proof[key]) for key in ("granted", "denied"))
    additions = new_preview_events(granted, denied, "windows")
    if (
        data["platform"] != "windows"
        or verified_native_cases(data, candidate, proof, (), snapshot=granted) is None
    ):
        raise ValueError("Browser refusal does not match the signed Windows package")
    shell = read_bound(proof["shell"])
    if not (
        shell["healthy"] > 32
        and 0 <= shell["restricted"] <= 32
        and shell["restored"] is True
        and shell["healthyAfter"] > 32
    ):
        raise ValueError("Windows did not demonstrate a reversible shell refusal")

    on, first_session, click, returned = _browser_trial(
        proof["granted_trial"], "granted", granted, data
    )
    off, second_session, off_click, _ = _browser_trial(
        proof["denied_trial"], "denied", denied, data
    )
    if (
        first_session == second_session
        or datetime.fromisoformat(off["started"])
        < datetime.fromisoformat(granted["read_at"])
        or off["localObservations"]
        or off["unsentOptionalEvents"] != 0
        or any(datetime.fromisoformat(e["occurred_at"]) >= off_click for e in additions)
    ):
        raise ValueError(
            "Consent withdrawal or optional activity after withdrawal could not be verified"
        )

    (local,) = on["localObservations"]
    local_time = datetime.fromisoformat(local["occurred_at"])
    # The receiver records milliseconds. Compare each timestamp at its own precision.
    precision = click.replace(microsecond=(click.microsecond // 1000) * 1000)
    outcomes = [
        row
        for row in granted["events"]
        if row.get("feature") == "updater_operation"
        and row.get("action") in ("manual_opened", "manual_failed")
        and precision <= datetime.fromisoformat(row["occurred_at"]) <= returned
    ]
    if len(outcomes) != 1 or not click <= local_time <= returned:
        raise ValueError("Expected one original browser outcome from the signed click")
    row = outcomes[0]
    dimensions = validate_dimensions(json.loads(row["dimensions"]))
    if not (
        row["event_id"] == local["event_id"]
        and row["action"] == local["action"] == "manual_failed"
        and row["event_name"] == "feature_used"
        and row["platform"] == "windows"
        and row["app_version"]
        == data["packaged_e2e"]["candidate_binding"]["candidate_version"]
        and row.get("failure_detail") is None
        and dimensions.get("build_revision") == data["source_commit"]
        and dimensions.get("update_trigger") == "manual"
        and datetime.fromisoformat(row["occurred_at"])
        == local_time.replace(microsecond=(local_time.microsecond // 1000) * 1000)
    ):
        raise ValueError(
            "Browser event did not match the signed installation and preview"
        )
    return {("updater_operation", "manual_failed")}
