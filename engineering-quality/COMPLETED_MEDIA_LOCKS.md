# Saving completed media on Windows

Windows can temporarily deny the final rename of a validated export while another process holds a file handle. The commit retries native sharing and lock violations (Windows errors 32 and 33) after 100, 200, 400 and 800 milliseconds. Each attempt checks the destination and file identity again. During backoff the worker checks cancellation at least every 50 milliseconds.

If the lock persists, the export reports the failed commit and the location of the retained, validated staging media. Existing output keeps its bytes. The run records which staging entry can be retained across a restart. An interrupted or unvalidated transfer follows the usual staging cleanup and recovery rules.

The [file commit](../yt_downloader/safe_output.py) and [regression tests](../tests/test_completed_media_locks.py) cover transient and persistent locks, destination changes and cancellation. Native tests should hold the actual file handle and independently check the output and staging paths after releasing it. A simulated sharing error cannot identify the process that held a file on a user's machine.
