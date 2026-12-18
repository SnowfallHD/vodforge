"""Only the provider listing is stubbed. Exercise a real HTTP transfer and MP4."""

import json
import shutil
import subprocess
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlsplit

import pytest

from tests.test_playlist_roundtrip import finished
from tests.test_source_copy import VIDEO, formats, make_pair
from yt_downloader import download_service as service
from yt_downloader.history import history_output_path, load_history
from yt_downloader.qt_quick.runtime import DownloadPreferences, DownloadRuntime


@pytest.mark.parametrize(
    ("target", "blocked", "expected", "requested"),
    [
        (None, "en", [], ["en"]),
        ("ru", "en", [], ["en"]),
        ("ru", "ru", ["en"], ["en", "ru"]),
        ("ru", "bad-ru", ["en"], ["en", "ru"]),
        ("ru", "bad-en", [], ["en"]),
        ("ru", "none", ["en", "ru"], ["en", "ru"]),
        ("fr", "none", ["en"], ["en"]),
        ("ru", "no-tracks", [], []),
        ("ru", "refresh", ["en"], ["en"]),
        ("ru", "mux-ru", ["en"], ["en", "ru"]),
        (None, "mux-en", [], ["en"]),
        ("ru", "media", None, []),
        ("ru", "cancel", None, ["en"]),
    ],
)
def test_caption_availability_never_restarts_video(
    tmp_path, monkeypatch, target, blocked, expected, requested
):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Media verification requires FFmpeg and FFprobe")
    for key in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    monkeypatch.setattr(service, "write_diagnostic", lambda *_: None)
    source = tmp_path / "source"
    source.mkdir()
    output = tmp_path / "library"
    output.mkdir()
    video, _ = make_pair(source, "h264", "aac", True)
    for lang, line in (("en", "Evening"), ("ru", "Вечер")):
        data = f"WEBVTT\n\n00:00:00.000 --> 00:00:01.700\n{line}\n"
        (source / f"{lang}.vtt").write_text(
            "not captions" if blocked == "bad-" + lang else data, encoding="utf-8"
        )
    if blocked.startswith("mux-"):
        from yt_dlp.postprocessor.ffmpeg import (
            FFmpegEmbedSubtitlePP,
            FFmpegPostProcessorError,
        )

        mux = FFmpegEmbedSubtitlePP.run_ffmpeg_multiple_files

        def fail_mux(self, inputs, path, options):
            if len(inputs) == (3 if blocked == "mux-ru" else 2):
                Path(path).write_bytes(b"incomplete mux")
                raise FFmpegPostProcessorError("bad text input")
            return mux(self, inputs, path, options)

        monkeypatch.setattr(
            FFmpegEmbedSubtitlePP, "run_ffmpeg_multiple_files", fail_mux
        )

    requests = []
    times = {}
    arrived, release = Event(), Event()

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            name = urlsplit(self.path).path.lstrip("/")
            requests.append(name)
            times[name] = time.monotonic()
            if blocked == "cancel" and name == "en.vtt":
                arrived.set()
                release.wait(15)
            if name == "expired.mp4":
                self.send_error(403)
                return
            if blocked == "media" and name == video.name:
                self.send_error(429)
                return
            if name == blocked + ".vtt":
                self.send_error(429)
                return
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(Handler, directory=str(source))
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/"

    def analyze(*args, **kwargs):
        [stream] = formats(progressive=True)
        expired = blocked == "refresh" and not requests
        stream.update(
            url=base + ("expired.mp4" if expired else video.name),
            filesize=video.stat().st_size,
        )
        captions = {
            "en-orig": [{"ext": "vtt", "url": base + "en.vtt?lang=en"}],
            "ru-en": [
                {
                    "ext": "vtt",
                    "url": base + "ru.vtt?lang=en&tlang=ru&sig=private-fixture",
                }
            ],
        }
        if blocked == "refresh" and not expired:
            del captions["ru-en"]
        return {
            "id": "4Jksab3786C",
            "title": "A walk",
            "extractor": "youtube",
            "extractor_key": "Youtube",
            "webpage_url": VIDEO,
            "duration": 2,
            "automatic_captions": {} if blocked == "no-tracks" else captions,
            "formats": [stream],
        }, ()

    monkeypatch.setattr(service, "_analyze_source_formats_step", analyze)
    runtime = DownloadRuntime()

    def start():
        return runtime.start(
            VIDEO,
            output,
            "MP4",
            "Everyday",
            preferences=DownloadPreferences(
                write_thumbnail=False, embed_metadata=False
            ),
            translated_subtitle_language=target,
        )

    try:
        job = start()
        if expected is None:
            if blocked == "cancel":
                assert arrived.wait(10)
                runtime.cancel()
                release.set()
            runtime.worker.join(20)
            assert not runtime.worker.is_alive()
            events = {k for k, _ in runtime.poll()}
            assert ("stopped" if blocked == "cancel" else "error") in events
            assert "done" not in events
            assert not runtime.history and not list(output.rglob("*.mp4"))
            assert requests == [video.name, *(lang + ".vtt" for lang in requested)]
            return
        finished(runtime)
        prefix = ["expired.mp4"] if blocked == "refresh" else []
        assert requests == [*prefix, video.name, *(lang + ".vtt" for lang in requested)]
        if len(requested) > 1:
            assert times["ru.vtt"] - times["en.vtt"] >= 1.95
        assert job.translated_subtitle_language == target
        assert not runtime.recovered
        [row] = runtime.history
        [restored] = load_history(runtime.history_path)
        assert restored["vodforge_subtitle_tracks"] == row["vodforge_subtitle_tracks"]
        assert (
            restored["vodforge_output_config_display"]
            == row["vodforge_output_config_display"]
        )
        assert [
            track["language"] for track in row["vodforge_subtitle_tracks"]
        ] == expected
        assert bool(row.get("vodforge_caption_summary")) == bool(expected)
        assert (
            row["vodforge_output_config_display"].get("translated_subtitle_language")
            == target
        )
        assert "private-fixture" not in str(row)
        assert "HTTP Error 429" not in str(job.activity_lines)
        path = history_output_path(row)
        assert list(output.rglob("*.mp4")) == [path]
        streams = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
            )
        )["streams"]
        assert [s["codec_type"] for s in streams] == ["video", "audio"] + [
            "subtitle"
        ] * len(expected)
        for i, lang in enumerate(expected):
            decoded = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-map",
                    f"0:s:{i}",
                    "-f",
                    "srt",
                    "-",
                ]
            ).decode()
            assert ("Evening" if lang == "en" else "Вечер") in decoded
        if blocked in {"ru", "en", "none"}:
            before = requests.copy()
            start()
            finished(runtime)
            assert requests == before
            [reused] = runtime.history
            assert history_output_path(reused) == path
            assert reused["vodforge_subtitle_tracks"] == row["vodforge_subtitle_tracks"]
            assert reused.get("vodforge_caption_summary") == row.get(
                "vodforge_caption_summary"
            )
    finally:
        release.set()
        runtime.close()
        server.shutdown()
        server.server_close()
        thread.join(2)
