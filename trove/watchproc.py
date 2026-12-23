"""Watches folders, as a process of its own. trove.watcher starts it and reads what it prints.

Starting to watch goes through every folder, and watchfiles does that without letting any
other Python run, in any thread. On a big library on a slow drive it takes minutes. Inside
the server that was minutes in which nothing at all got an answer.

Prints one JSON list of changed paths a line: an empty one every few seconds, so that this
process ends by itself when nobody reads it any more.
"""

from __future__ import annotations

import json
import os
import sys

BATCH = 200


def main(paths: list[str], polling: bool) -> None:
    from watchfiles import watch

    if hasattr(os, "nice"):
        os.nice(10)  # going through the folders can wait for whoever is using Trove
    for changes in watch(*paths, recursive=True, force_polling=polling, poll_delay_ms=10_000,
                         rust_timeout=5_000, yield_on_timeout=True):
        changed = [path for _, path in changes]
        for i in range(0, len(changed) or 1, BATCH):
            print(json.dumps(changed[i:i + BATCH]), flush=True)


if __name__ == "__main__":
    try:
        main(json.loads(sys.argv[1]), sys.argv[2] == "polling")
    except (BrokenPipeError, KeyboardInterrupt):
        os._exit(0)
    except Exception as exc:  # noqa: BLE001 - one line in the server's log, not a traceback
        print(f"folder watching: {exc}", file=sys.stderr)
        sys.exit(1)
