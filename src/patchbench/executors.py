"""Executors run the shared eval script for one task and one submission.

The local executor runs the script directly on this machine with a hard
timeout. It is **not a sandbox**: a submitted patch is code, and here it runs
with the caller's permissions and network. It exists for trusted fixtures and
tests only, and every result it produces says so in its executor name.
Untrusted patches belong in the Docker executor.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from patchbench.evalscript import eval_script
from patchbench.models import Task


@dataclass(frozen=True)
class RunOutput:
    log: str
    timed_out: bool
    duration_seconds: float


class Executor(Protocol):
    name: str

    def run(self, task: Task, submission: Path, timeout: float) -> RunOutput: ...


def stage(task: Task, submission: Path, workdir: Path) -> None:
    """Copy the repository and both patches into a fresh working folder."""
    shutil.copytree(task.repo, workdir / "repo")
    shutil.copyfile(submission, workdir / "submission.patch")
    shutil.copyfile(task.test_patch, workdir / "test.patch")


class LocalExecutor:
    name = "local (not a sandbox: trusted fixtures only)"

    def __init__(self, python: str = sys.executable) -> None:
        self.python = python

    def run(self, task: Task, submission: Path, timeout: float) -> RunOutput:
        with tempfile.TemporaryDirectory(prefix="patchbench-") as tmp:
            work = Path(tmp)
            stage(task, submission, work)
            script = work / "run.sh"
            script.write_text(
                eval_script(
                    [*task.fail_to_pass, *task.pass_to_pass],
                    repo=str(work / "repo"),
                    submission=str(work / "submission.patch"),
                    test_patch=str(work / "test.patch"),
                    python=self.python,
                )
            )
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(work),
                "PYTHONDONTWRITEBYTECODE": "1",
                "GIT_CONFIG_NOSYSTEM": "1",
            }
            start = time.monotonic()
            # A new session makes the script the leader of its own process group,
            # so a timeout can kill pytest and anything the patch started too.
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, script generated above
                ["bash", str(script)],  # noqa: S607
                cwd=work,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            try:
                out, _ = proc.communicate(timeout=timeout)
                timed_out = False
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                out, _ = proc.communicate()
                timed_out = True
            return RunOutput(out or "", timed_out, time.monotonic() - start)
