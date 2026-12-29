# Recovering from a refused media transfer

If the server returns HTTP 403 for a selected media request, VODForge can
request fresh metadata once and retry the same formats. The
[transfer guards](../yt_downloader/transfer_refresh.py) decide which requests
qualify. The [download service](../yt_downloader/download_service.py) preserves
the session, access settings, cancellation checks and analysis timeout.

## Which bytes can be reused

- **Finished video, refused audio.** For a split MP4 transfer without selected
  captions, match the error to the selected audio URL and the finished video
  to a regular file in staging. Verify source ID, duration, selected formats,
  codec and media properties. The audio link must change. Reuse the video only
  when the staged file is unchanged and the signed media revision and byte
  count agree. Otherwise restart both streams with the refreshed metadata.
- **Other selected streams.** A refusal on the first stream, a manifest or
  a matching fragment can also qualify. This includes MP3 and Original audio.
  Restart from the beginning with the same selection. For a captioned transfer,
  retain only selections that can still be verified.

A restricted source, protected format, unrelated request, changed source or
incompatible selection stops recovery. A second refusal ends the attempt.
The app never changes credentials or lowers the selected quality during
refresh. Normal output validation, [file commit](COMPLETED_MEDIA_LOCKS.md)
and staging cleanup still apply.

## Check the behavior

```sh
python -m pytest -q tests/test_transfer_refresh.py
```

The [tests](../tests/test_transfer_refresh.py) use synthetic metadata and a
loopback server. Check request counts, the contents of the final media,
cancellation, stale or incomplete files and a second refusal. Keep these
results separate from observations about a live provider's availability.
