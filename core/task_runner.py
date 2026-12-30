"""Bounded background task execution for work initiated by the UI."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import RLock
from typing import Callable, Optional


class TaskRunner:
    """Run short background jobs with bounded concurrency and deduplication.

    A key represents one logical job. Submitting the same key while it is in
    flight is ignored, which prevents repeated clicks or polling ticks from
    spawning unbounded AI requests.
    """

    def __init__(self, max_workers: int = 4) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="oguri-task")
        # RLock also covers the case where a very short future completes
        # before add_done_callback returns and invokes the callback inline.
        self._lock = RLock()
        self._active: dict[str, Future] = {}
        self._closed = False

    def submit(self, key: str, fn: Callable, *args, **kwargs) -> Optional[Future]:
        with self._lock:
            if self._closed or key in self._active:
                return None
            future = self._executor.submit(fn, *args, **kwargs)
            self._active[key] = future

        def clear(done: Future) -> None:
            with self._lock:
                if self._active.get(key) is done:
                    self._active.pop(key, None)

        future.add_done_callback(clear)
        return future

    def shutdown(self, wait: bool = False) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._executor.shutdown(wait=wait, cancel_futures=True)

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)
