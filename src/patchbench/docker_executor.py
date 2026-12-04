"""Docker executor: run a submission inside a locked-down, throwaway container.

Submitted patches are untrusted code. Each evaluation gets a new container:

- no network (``--network none``);
- not root (uid 10001), all Linux capabilities dropped, no privilege escalation;
- read-only root filesystem; the task is mounted read-only and copied into a
  size-limited ``/tmp`` before anything runs;
- memory, CPU and process-count limits (a fork bomb hits ``--pids-limit``);
- a hard wall-clock timeout after which the container is killed and removed.

The container runs the same eval script as the local executor, so the two
must agree on every fixture verdict.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from patchbench.evalscript import eval_script
from patchbench.executors import RunOutput, stage
from patchbench.models import Task

DEFAULT_IMAGE = "patchbench-runner:local"
STARTUP_GRACE_SECONDS = 15.0


@dataclass(frozen=True)
class Limits:
    memory: str = "512m"
    cpus: str = "1"
    pids: int = 128
    tmp_size: str = "256m"


def docker_command(name: str, image: str, staged: Path, limits: Limits) -> list[str]:
    """The full ``docker run`` argv. Kept pure so its isolation flags can be tested."""
    return [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "--network",
        "none",
        "--user",
        "10001:10001",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--tmpfs",
        f"/tmp:rw,size={limits.tmp_size},mode=1777",  # noqa: S108 - container-private tmpfs
        "--memory",
        limits.memory,
        "--memory-swap",
        limits.memory,
        "--cpus",
        limits.cpus,
        "--pids-limit",
        str(limits.pids),
        "--env",
        "PYTHONDONTWRITEBYTECODE=1",
        "--env",
        "HOME=/tmp",
        "--volume",
        f"{staged}:/task:ro",
        image,
        "bash",
        "-c",
        "mkdir -p /tmp/work && cp -r /task/repo /tmp/work/repo && exec bash /task/run.sh",
    ]


def make_readable_by_container(staged: Path) -> None:
    """The container runs as uid 10001, not the host user: let it read (not write) the copy."""
    for path in [staged, *staged.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)


class DockerExecutor:
    name = "docker (sandbox: no network, non-root, read-only, resource limits)"

    def __init__(self, image: str | None = None, limits: Limits | None = None) -> None:
        self.image = image or os.environ.get("PATCHBENCH_IMAGE", DEFAULT_IMAGE)
        self.limits = limits or Limits()
        if shutil.which("docker") is None:
            raise ValueError("the docker executor needs the docker CLI and a running daemon")

    def run(self, task: Task, submission: Path, timeout: float) -> RunOutput:
        with tempfile.TemporaryDirectory(prefix="patchbench-docker-") as tmp:
            staged = Path(tmp)
            stage(task, submission, staged)
            (staged / "run.sh").write_text(
                eval_script(
                    [*task.fail_to_pass, *task.pass_to_pass],
                    repo="/tmp/work/repo",  # noqa: S108 - inside the container's tmpfs
                    submission="/task/submission.patch",
                    test_patch="/task/test.patch",
                )
            )
            make_readable_by_container(staged)
            name = f"patchbench-{uuid.uuid4().hex[:12]}"
            start = time.monotonic()
            try:
                proc = subprocess.run(  # noqa: S603 - argv built by docker_command
                    docker_command(name, self.image, staged, self.limits),
                    capture_output=True,
                    text=True,
                    timeout=timeout + STARTUP_GRACE_SECONDS,
                )
                log, timed_out = proc.stdout + proc.stderr, False
            except subprocess.TimeoutExpired as exc:
                subprocess.run(["docker", "rm", "--force", name], capture_output=True)  # noqa: S603, S607
                partial = exc.stdout or b""
                # TimeoutExpired carries bytes even when text=True was requested.
                log = partial.decode(errors="replace") if isinstance(partial, bytes) else partial
                timed_out = True
            return RunOutput(log, timed_out, time.monotonic() - start)
