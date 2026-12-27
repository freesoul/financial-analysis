"""Lightweight CLI progress reporting (Milestone 7.6+).

Progress is written to **stderr** only so stdout stays machine-readable for ``--format json``
and pipes. It is enabled automatically when stderr is an interactive terminal, and can be
controlled explicitly with ``INVEST_PROGRESS``:

* ``auto``   (default) show only when stderr is a TTY
* ``always`` show even when redirected/logged
* ``never``  disable progress output

Output is intentionally simple, deterministic and secret-free: task labels, numbered current
steps, elapsed times, and periodic "still running" heartbeats for long operations. No portfolio
amounts, prompts, credentials or provider payloads are printed.
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
import time
from typing import Any

PREFIX = "[invest]"
DEFAULT_HEARTBEAT_SECONDS = 15.0


def _format_duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, remainder = divmod(round(seconds), 60)
    return f"{minutes}m {remainder:02d}s"


class ProgressTask:
    """One labelled CLI task with a stack-friendly current-step tracker."""

    def __init__(self, reporter: ProgressReporter, label: str, detail: str | None = None):
        self.reporter = reporter
        self.label = label
        self.detail = detail
        self.started = time.monotonic()
        self.step_count = 0
        self.current_step: str | None = None
        self.current_step_started: float | None = None
        self.failed = False
        self.error_label: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def prefix(self) -> str:
        """Return the task label prefix used in progress lines."""
        return f"{PREFIX} {self.label}" + (f" ({self.detail})" if self.detail else "")

    def step(self, label: str, detail: str | None = None) -> None:
        """Advance to a numbered step, completing the previous step if any."""
        self.reporter.start_step(self, label, detail)

    def info(self, message: str) -> None:
        """Emit an informational progress line."""
        self.reporter.write(f"{self.prefix()} > {message}")

    def fail(self, exc: BaseException | str) -> None:
        """Mark the task as failed; the context exit reports failure instead of done."""
        self.failed = True
        self.error_label = type(exc).__name__ if isinstance(exc, BaseException) else str(exc)

    def finish_step(self) -> None:
        """Complete the current step and emit its elapsed time."""
        if self.current_step is None or self.current_step_started is None:
            return
        elapsed = time.monotonic() - self.current_step_started
        self.reporter.write(f"{self.prefix()} > [{self.step_count}] {self.current_step} — done ({_format_duration(elapsed)})")
        self.current_step = None
        self.current_step_started = None

    def _heartbeat_loop(self) -> None:
        interval = self.reporter.heartbeat_seconds
        if interval <= 0:
            return
        while not self._stop.wait(interval):
            if self.reporter.current_task() is not self:
                continue
            if self.current_step and self.current_step_started is not None:
                elapsed = time.monotonic() - self.current_step_started
                self.reporter.write(f"{self.prefix()} > [{self.step_count}] {self.current_step} ... still running ({_format_duration(elapsed)})")
            else:
                elapsed = time.monotonic() - self.started
                self.reporter.write(f"{self.prefix()} > still running ({_format_duration(elapsed)})")

    def __enter__(self) -> ProgressTask:
        self.reporter._push_task(self)
        if self.reporter.enabled:
            self.reporter.write(f"{self.prefix()} > starting")
            if self.reporter.heartbeat_seconds > 0:
                self._thread = threading.Thread(target=self._heartbeat_loop, name="invest-progress-heartbeat", daemon=True)
                self._thread.start()
        return self

    def __exit__(self, exc_type, exc, _tb) -> bool:
        self._stop.set()
        if exc_type is not None and not self.failed:
            self.failed = True
            self.error_label = exc_type.__name__
        if self.reporter.current_task() is self:
            self.finish_step()
        self.reporter._pop_task(self)
        if self.reporter.enabled:
            elapsed = _format_duration(time.monotonic() - self.started)
            if self.failed:
                suffix = f": {self.error_label}" if self.error_label else ""
                self.reporter.write(f"{self.prefix()} > failed ({elapsed}){suffix}")
            else:
                self.reporter.write(f"{self.prefix()} > done ({elapsed})")
        return False


class ProgressReporter:
    """Thread-safe stderr progress reporter with nested tasks and heartbeats."""

    def __init__(
        self,
        stream: Any | None = None,
        *,
        enabled: bool = True,
        heartbeat_seconds: float = DEFAULT_HEARTBEAT_SECONDS,
    ):
        self.stream = stream if stream is not None else sys.stderr
        self.enabled = bool(enabled)
        self.heartbeat_seconds = max(0.0, float(heartbeat_seconds or 0.0))
        self._lock = threading.RLock()
        self._tasks: list[ProgressTask] = []

    def write(self, line: str) -> None:
        """Write one progress line to stderr."""
        if not self.enabled:
            return
        with self._lock:
            try:
                self.stream.write(line + "\n")
                self.stream.flush()
            except (OSError, ValueError):
                pass

    def _push_task(self, active: ProgressTask) -> None:
        with self._lock:
            self._tasks.append(active)

    def _pop_task(self, active: ProgressTask) -> None:
        with self._lock:
            for index in range(len(self._tasks) - 1, -1, -1):
                if self._tasks[index] is active:
                    del self._tasks[index]
                    break

    def current_task(self) -> ProgressTask | None:
        """Return the innermost active task or ``None``."""
        with self._lock:
            return self._tasks[-1] if self._tasks else None

    def start_step(self, active: ProgressTask, label: str, detail: str | None = None) -> None:
        """Start a numbered step on a task, completing its previous step."""
        if not self.enabled:
            return
        with self._lock:
            active.finish_step()
            active.step_count += 1
            active.current_step = str(label)
            active.current_step_started = time.monotonic()
        suffix = f" ({detail})" if detail else ""
        self.write(f"{active.prefix()} > [{active.step_count}] {active.current_step}{suffix} ...")

    def task(self, label: str, detail: str | None = None) -> ProgressTask:
        """Return a context-managed task."""
        return ProgressTask(self, str(label), detail=detail)

    def step(self, label: str, detail: str | None = None) -> None:
        """Advance the active task; no-op when disabled or no task is active."""
        active = self.current_task()
        if active is None or not self.enabled:
            return
        active.step(label, detail)

    def info(self, message: str) -> None:
        """Emit an informational line for the active task."""
        active = self.current_task()
        if active is not None and self.enabled:
            active.info(message)


class _NullReporter(ProgressReporter):
    """Disabled reporter used when no CLI progress session is active."""

    def __init__(self) -> None:
        super().__init__(sys.stderr, enabled=False, heartbeat_seconds=0.0)


_REPORTER: ProgressReporter = _NullReporter()
_REPORTER_LOCK = threading.RLock()


def get_reporter() -> ProgressReporter:
    """Return the process-wide active progress reporter."""
    with _REPORTER_LOCK:
        return _REPORTER


def set_reporter(reporter: ProgressReporter) -> ProgressReporter:
    """Set the process-wide active progress reporter and return it."""
    global _REPORTER  # pylint: disable=global-statement
    with _REPORTER_LOCK:
        _REPORTER = reporter
        return reporter


@contextlib.contextmanager
def use_reporter(reporter: ProgressReporter):
    """Temporarily activate a reporter (used by tests and embedding callers)."""
    previous = get_reporter()
    set_reporter(reporter)
    try:
        yield reporter
    finally:
        set_reporter(previous)


def configure_from_env(stream: Any | None = None) -> ProgressReporter:
    """Configure the global reporter from ``INVEST_PROGRESS`` and stderr TTY state."""
    target = stream if stream is not None else sys.stderr
    setting = str(os.environ.get("INVEST_PROGRESS", "auto") or "auto").strip().lower()
    if setting in {"never", "0", "false", "no", "off", "quiet"}:
        enabled = False
    elif setting in {"always", "1", "true", "yes", "on"}:
        enabled = True
    else:
        try:
            enabled = bool(target.isatty())
        except (AttributeError, ValueError):
            enabled = False
    if str(os.environ.get("INVEST_QUIET", "")).strip().lower() in {"1", "true", "yes", "on"}:
        enabled = False
    heartbeat = DEFAULT_HEARTBEAT_SECONDS
    raw_heartbeat = os.environ.get("INVEST_PROGRESS_HEARTBEAT_SECONDS")
    if raw_heartbeat:
        try:
            heartbeat = float(raw_heartbeat)
        except ValueError:
            heartbeat = DEFAULT_HEARTBEAT_SECONDS
    return set_reporter(ProgressReporter(target, enabled=enabled, heartbeat_seconds=heartbeat))


def task(label: str, detail: str | None = None) -> ProgressTask:
    """Create a task using the active reporter."""
    return get_reporter().task(label, detail=detail)


def step(label: str, detail: str | None = None) -> None:
    """Advance the active task step."""
    get_reporter().step(label, detail=detail)


def info(message: str) -> None:
    """Emit an informational progress line on the active task."""
    get_reporter().info(message)


__all__ = [
    "PREFIX",
    "ProgressReporter",
    "ProgressTask",
    "configure_from_env",
    "get_reporter",
    "info",
    "set_reporter",
    "step",
    "task",
    "use_reporter",
]
