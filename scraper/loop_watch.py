"""Name the code that blocks the event loop.

The web app and the worker share one loop, so any synchronous call on it stops
every page. Until 2026-12-27 that was invisible: the log showed a healthy worker
while visitors waited 15 s and more. A thread watches a heartbeat and, when it
is late, logs the main thread's stack *while it is still blocked*.
"""
from __future__ import annotations

import asyncio
import resource
import sys
import threading
import time
import traceback

import structlog
from anyio import to_thread

log = structlog.get_logger()

#: A beat later than this is a stall a visitor notices.
STALL_S = 2.0
_BEAT_S = 0.5
#: At most one report per this many seconds: the log is a 30 MB ring.
_REPORT_EVERY_S = 20.0
_OPEN_FILES = 65_536
#: Page handlers running at once. Rendering is Python, so more threads finish no
#: sooner; they only make the event loop queue longer for the interpreter lock.
PAGE_THREADS = 8


def limit_page_threads(total: int = PAGE_THREADS) -> None:
    """Bound the pool FastAPI runs `def` handlers on. Call on the running loop."""
    to_thread.current_default_thread_limiter().total_tokens = total


def raise_open_file_limit(target: int = _OPEN_FILES) -> int:
    """Lift the soft descriptor limit (1024 in the container) towards the hard one."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = target if hard == resource.RLIM_INFINITY else min(target, hard)
    if soft != resource.RLIM_INFINITY and soft < wanted:
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
        except (OSError, ValueError) as exc:
            log.warning("open_file_limit_unchanged", soft=soft, error=str(exc))
    return resource.getrlimit(resource.RLIMIT_NOFILE)[0]


def _stack(thread_id: int) -> str:
    """Innermost frames of a thread, ours preferred, as one short line."""
    frame = sys._current_frames().get(thread_id)
    if frame is None:
        return ""
    frames = traceback.extract_stack(frame)
    ours = [f for f in frames if "/scraper/" in f.filename][-6:]
    picked = ours + [f for f in frames[-2:] if f not in ours]
    return " > ".join(
        f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno}:{f.name}" for f in picked)


async def watch_loop(stall_s: float = STALL_S,
                     report_every_s: float = _REPORT_EVERY_S) -> None:
    """Run until cancelled. Must be started on the loop it is to watch."""
    beat = [time.monotonic()]
    stop = threading.Event()
    loop_thread = threading.get_ident()

    def _watch() -> None:
        last_report = float("-inf")
        while not stop.wait(_BEAT_S):
            now = time.monotonic()
            late = now - beat[0]
            if late > stall_s and now - last_report > report_every_s:
                last_report = now
                log.warning("event_loop_blocked", for_s=round(late, 1),
                            where=_stack(loop_thread))

    threading.Thread(target=_watch, name="loop-watch", daemon=True).start()
    try:
        while True:
            beat[0] = time.monotonic()
            await asyncio.sleep(_BEAT_S)
    finally:
        stop.set()
