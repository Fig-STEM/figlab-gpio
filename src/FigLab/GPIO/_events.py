"""Edge detection for ``add_event_detect``: one background thread for all inputs.

Each watched line's file descriptor is registered with a selector. When the
kernel (or the simulator) queues edges, the thread reads them, drops the ones
inside the bounce time, sets the line's "event detected" flag and calls its
callbacks one after another, as RPi.GPIO does. Callbacks run on this thread,
never while a FigLab.GPIO lock is held, so they may call any GPIO function.

Lock order: the controller's lock, then this loop's lock. The thread takes the
controller's lock only to read events (the backends' line objects aren't
thread-safe), and never holds a lock while running callbacks.
"""

from __future__ import annotations

import selectors
import socket
import threading
import traceback
from typing import Any, Callable, Dict, List, Optional

from .backends import Edge, EdgeEvent, LineHandle

Callback = Callable[[int], Any]


class Watch:
    """Edge detection on one channel."""

    def __init__(self, handle: LineHandle, channel: int, edge: Edge,
                 bouncetime_ms: Optional[int]) -> None:
        self.handle = handle
        self.channel = channel  # the number the program used, passed to callbacks
        self.edge = edge
        self.bounce_ns = (bouncetime_ms or 0) * 1_000_000
        self.callbacks: List[Callback] = []
        self.detected = False
        self.last_ns: Optional[int] = None

    def accept(self, events: List[EdgeEvent]) -> int:
        """Apply the edge filter and bounce time; returns how many count."""
        n = 0
        for e in events:
            if not self.edge.matches(e.rising):
                continue
            if self.last_ns is not None and e.timestamp_ns - self.last_ns < self.bounce_ns:
                continue
            self.last_ns = e.timestamp_ns
            n += 1
        if n:
            self.detected = True
        return n


class EventLoop:
    def __init__(self, controller_lock: Any) -> None:
        self._controller_lock = controller_lock
        self._lock = threading.Lock()
        self._selector: Optional[selectors.BaseSelector] = None
        self._wake_r: Optional[socket.socket] = None
        self._wake_w: Optional[socket.socket] = None
        self._watches: Dict[int, Watch] = {}  # fd -> watch
        self._thread: Optional[threading.Thread] = None
        self._stop: Optional[threading.Event] = None  # the running thread's own flag

    def _start(self) -> None:
        # Called with self._lock held.
        if self._thread is not None:
            return
        self._selector = selectors.DefaultSelector()
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)
        self._selector.register(self._wake_r, selectors.EVENT_READ)
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(self._selector, self._wake_r, self._wake_w, self._stop),
            name="FigLab.GPIO events", daemon=True)
        self._thread.start()

    def _wake(self) -> None:
        if self._wake_w is not None:
            try:
                self._wake_w.send(b"!")
            except (BlockingIOError, InterruptedError, OSError):
                pass

    def watch(self, w: Watch) -> None:
        fd = w.handle.fileno()
        with self._lock:
            self._start()
            assert self._selector is not None
            self._watches[fd] = w
            self._selector.register(fd, selectors.EVENT_READ)
            self._wake()

    def unwatch(self, w: Watch) -> None:
        with self._lock:
            for fd, other in list(self._watches.items()):
                if other is w:
                    del self._watches[fd]
                    if self._selector is not None:
                        try:
                            self._selector.unregister(fd)
                        except (KeyError, ValueError, OSError):
                            pass
            self._wake()

    def close(self) -> None:
        """Stop the thread (after its current callback, if called from one)."""
        with self._lock:
            thread, stop = self._thread, self._stop
            if thread is None or stop is None:
                return
            stop.set()
            self._watches.clear()
            self._wake()
            # The next watch() starts a fresh thread with its own selector.
            self._thread = self._stop = self._selector = None
            self._wake_r = self._wake_w = None
        if thread is not threading.current_thread():
            thread.join(timeout=5)

    def _run(self, selector: selectors.BaseSelector, wake_r: socket.socket,
             wake_w: socket.socket, stop: threading.Event) -> None:
        try:
            # Checked before each select(): close() sets `stop` before it sends
            # its wake-up byte, so if a drain below swallowed that byte, `stop`
            # is already set here.
            while not stop.is_set():
                ready = selector.select()
                if stop.is_set():
                    return
                fired: List[Watch] = []
                for key, _ in ready:
                    if key.fileobj is wake_r:
                        try:
                            while wake_r.recv(4096):
                                pass
                        except (BlockingIOError, InterruptedError):
                            pass
                        continue
                    with self._controller_lock, self._lock:
                        if stop.is_set():
                            return
                        w = self._watches.get(key.fd)  # type: ignore[arg-type]
                        if w is None:
                            continue  # removed meanwhile
                        try:
                            events = w.handle.read_events()
                        except Exception:
                            events = []
                        count = w.accept(events)
                    fired.extend([w] * count)
                for w in fired:
                    if stop.is_set():
                        return
                    for cb in list(w.callbacks):
                        try:
                            cb(w.channel)
                        except Exception:
                            traceback.print_exc()
        finally:
            selector.close()
            wake_r.close()
            wake_w.close()
