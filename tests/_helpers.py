"""Shared test helpers.

``run_cli`` invokes the real CLI entry point (``invest.cli.main``) in-process
with captured stdout/stderr, an explicit working directory and a restored
environment.  It returns an object with the same ``returncode``/``stdout``/
``stderr`` surface as ``subprocess.CompletedProcess`` so existing assertions
are unchanged, without paying a fresh interpreter startup per CLI call.

``run_cli_subprocess`` is the real ``python -m invest`` subprocess form; suites
keep at most one such smoke invocation per area to prove the module entry
point still works end to end.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def run_cli(args, *, cwd=None, env_extra=None, pop_env=()):
    """Run ``invest.cli.main(args)`` in-process; returns a CompletedProcess-like result."""
    from invest.cli import main

    stdout, stderr = io.StringIO(), io.StringIO()
    saved_env = dict(os.environ)
    try:
        for key in pop_env:
            os.environ.pop(key, None)
        if env_extra:
            os.environ.update(env_extra)
        with chdir(Path(cwd) if cwd is not None else ROOT), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                result = main(list(args))
            except SystemExit as exc:
                if exc.code is None:
                    returncode = 0
                elif isinstance(exc.code, int):
                    returncode = exc.code
                else:
                    returncode = 1
            else:
                returncode = 0 if result is None else int(result)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
    return SimpleNamespace(args=list(args), returncode=returncode, stdout=stdout.getvalue(), stderr=stderr.getvalue())


def run_cli_subprocess(args, *, cwd=None, env_extra=None, pop_env=()):
    """Run ``python -m invest ...`` as a real subprocess (one smoke per area)."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    for key in pop_env:
        env.pop(key, None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "invest", *args],
        cwd=Path(cwd) if cwd is not None else ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
