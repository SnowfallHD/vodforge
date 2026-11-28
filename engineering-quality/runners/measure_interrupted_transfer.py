"""Count bytes on the wire when a packaged app closes and resumes an HLS video."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

from release_journey import FixtureHTTPServer, Journey, wait_for


def run(app: Path, output: Path, fixture: Path) -> dict:
    from quality_harness.pipeline import _diagnostic_timing

    if output.exists():
        raise ValueError("Use a new output directory for each measurement.")
    output.mkdir(parents=True)
    journey = Journey(app, output, "")
    env = journey.environment()
    driver = journey.driver
    route = "/slow/page"
    size = sum(p.stat().st_size for p in (fixture / "hls-long").glob("*.ts"))
    if not size:
        raise ValueError("The HLS fixture has no transport-stream segments.")

    def wire_bytes(server: FixtureHTTPServer) -> int:
        return sum(
            n
            for path, n in server.state.snapshot()["bytes_sent"].items()
            if path.startswith("/slow/hls/") and path.endswith(".ts")
        )

    def partial_bytes() -> int:
        largest = 0
        for partial in journey.downloads.rglob("*.part"):
            try:
                largest = max(largest, partial.stat().st_size)
            except FileNotFoundError:
                continue
        return largest

    def launch() -> None:
        driver.launch(journey.app, env, output / "app.log")
        journey.wait_ready()
        journey.dismiss_first_run()

    with FixtureHTTPServer(fixture, slow_chunk_delay=0.005) as server:
        try:
            launch()
            # A first-run welcome may appear shortly after the main window.
            for _ in range(10):
                if journey.dismiss_first_run():
                    break
                time.sleep(0.2)
            url = server.url(route)
            journey.submit(url)
            staged = wait_for(
                lambda: value if (value := partial_bytes()) >= 0.80 * size else 0,
                160,
                "80% of the file in staging",
                interval=0.04,
            )
            driver.close()
            driver.press(
                journey.control("AXButton", ("Close anyway",), 10, "close and pause")
            )
            first_exit = driver.process.wait(timeout=60)
            if first_exit:
                raise RuntimeError(f"First launch exited with {first_exit}")
            before = wire_bytes(server)
            (diagnostics,) = journey.home.rglob("latest.log")
            prior_log = diagnostics.read_bytes()
            launch()
            button = journey.control(
                "AXButton", ("Resume all", "Resume", "Retry run"), 40, "Resume"
            )
            started = time.monotonic()
            driver.press(button)
            media = journey.wait_for_new_media([], 240, "the resumed export")
            probe = journey.probe(media)
            total = wire_bytes(server)
            seconds = time.monotonic() - started
            complete_log = diagnostics.read_bytes()
            new_log = complete_log.removeprefix(prior_log).decode("utf-8")
            timings = _diagnostic_timing(new_log)
            if not all(
                key in timings
                for key in (
                    "source_analysis_seconds",
                    "download_and_postprocess_seconds",
                    "transcode_seconds",
                    "validation_seconds",
                    "atomic_commit_seconds",
                )
            ):
                raise RuntimeError(
                    "The completed attempt lacks pipeline timing evidence."
                )
            driver.press(journey.control("AXButton", ("Watch",), 20, "Watch"))
            driver.press(
                journey.control("AXButton", ("Play",), 20, "Play the saved video")
            )

            def played_seconds() -> float:
                for path in journey.home.rglob("watch-progress.json"):
                    records = json.loads(path.read_text(encoding="utf-8")).get(
                        "items", {}
                    )
                    if len(records) == 1:
                        return float(next(iter(records.values())).get("position", 0))
                return 0

            progress = wait_for(
                played_seconds, 25, "saved playback position", interval=0.15
            )
            playback_observed = time.monotonic() - started
            subprocess.run(
                [
                    str(driver.helper(journey.app, "ffmpeg")),
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(media),
                    "-f",
                    "null",
                    "-",
                ],
                check=True,
                timeout=90,
            )
            driver.close()
            second_exit = driver.process.wait(timeout=60)
            if (
                second_exit
                or len(journey.saved_media()) != 1
                or probe["streams"] != ["audio", "video"]
            ):
                raise RuntimeError(
                    "Resume did not produce exactly one playable export and clean exit."
                )
            for journal in journey.home.rglob("active-run.json"):
                if json.loads(journal.read_text(encoding="utf-8")).get(
                    "recovered_failures"
                ):
                    raise RuntimeError("The resumed export left an unresolved issue.")
            return {
                "recovered_issues_after_resume": 0,
                "source_bytes": size,
                "staged_at_close_request": staged,
                "staged_percent": round(100 * staged / size, 2),
                "first_launch_wire_bytes": before,
                "resumed_wire_bytes": total - before,
                "resume_to_verified_file_seconds": round(seconds, 3),
                "resume_to_observed_playback_seconds": round(playback_observed, 3),
                "observed_player_position_seconds": progress,
                "resumed_stage_timings": timings,
                "total_wire_bytes": total,
                "output": probe,
                "full_decode": True,
                "exit_codes": [first_exit, second_exit],
            }
        finally:
            if driver.process is not None and driver.process.poll() is None:
                driver.kill()
                driver.process.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--fixture",
        type=Path,
        required=True,
        help="Fixture root with hls-long/master.m3u8 and its media segments",
    )
    opts = parser.parse_args()
    report = run(opts.app, opts.output, opts.fixture)
    (opts.output / "result.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report))
