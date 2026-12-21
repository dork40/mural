"""A few background workers for the window's slow jobs (making and fetching thumbnails).

One thread per picture meant one GStreamer pipeline per video, all at once. Here a fixed number of
workers go through the queue in order, and asking for the same key twice does the work once.
They are daemon threads, so closing the window never waits for a queue to finish."""
import threading
from collections import deque


class Workers:
    def __init__(self, count):
        self.count = count
        self._cond = threading.Condition()
        self._queue = deque()
        self._waiting = {}        # key -> callbacks, for jobs that are queued or running
        self._threads = 0
        self._idle = 0

    def submit(self, key, work, done):
        """Run work() on a worker, then done(result) on that same worker (None if it failed)."""
        with self._cond:
            if key in self._waiting:
                self._waiting[key].append(done)
                return
            self._waiting[key] = [done]
            self._queue.append((key, work))
            if self._idle >= len(self._queue):
                self._cond.notify()
            elif self._threads < self.count:
                self._threads += 1
                threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self._cond:
                while not self._queue:
                    self._idle += 1
                    self._cond.wait()
                    self._idle -= 1
                key, work = self._queue.popleft()
            try:
                result = work()
            except Exception:  # noqa: BLE001 - a failed job must not take the worker with it
                result = None
            with self._cond:
                callbacks = self._waiting.pop(key)
            for done in callbacks:
                try:
                    done(result)
                except Exception:  # noqa: BLE001
                    pass
