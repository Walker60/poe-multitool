"""Background jobs on daemon threads.

QThreadPool waits for running jobs when the app exits, so one blocked in a slow download holds
up quitting for as long as its timeout. These threads are daemons: the process exits without
waiting for them. Jobs report back through Qt signals (queued to the GUI thread), as before.
"""
from __future__ import annotations

import queue
import threading
from typing import Callable


class DaemonPool:
    def __init__(self, threads: int = 1, name: str = "worker"):
        self._queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._size, self._name = threads, name
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

    def start(self, job) -> None:
        """Queue `job` (a callable, or an object with run())."""
        self._queue.put(job.run if hasattr(job, "run") else job)
        with self._lock:
            if len(self._threads) < self._size:
                t = threading.Thread(target=self._loop, name=f"{self._name}-{len(self._threads)}",
                                     daemon=True)
                self._threads.append(t)
                t.start()

    def clear(self) -> None:
        """Drop the jobs that haven't started."""
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass

    def _loop(self) -> None:
        while True:
            job = self._queue.get()
            try:
                job()
            except Exception:       # a job reports its own errors; never kill the thread
                pass
