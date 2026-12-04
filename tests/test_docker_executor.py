import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from patchbench.docker_executor import (
    DEFAULT_IMAGE,
    DockerExecutor,
    Limits,
    docker_command,
    make_readable_by_container,
)
from patchbench.models import Verdict, load_task
from patchbench.runner import bench, evaluate

FIXTURES = Path(__file__).parent.parent / "fixtures"
FAKE = Path(__file__).parent / "fake_docker"


def flag_value(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


def test_docker_command_has_every_isolation_flag(tmp_path: Path) -> None:
    argv = docker_command("pb-1", "img:1", tmp_path, Limits(memory="256m", pids=64))
    assert argv[:3] == ["docker", "run", "--rm"]
    assert flag_value(argv, "--network") == "none"
    assert flag_value(argv, "--user") == "10001:10001"
    assert flag_value(argv, "--cap-drop") == "ALL"
    assert flag_value(argv, "--security-opt") == "no-new-privileges"
    assert "--read-only" in argv
    assert flag_value(argv, "--memory") == flag_value(argv, "--memory-swap") == "256m"
    assert flag_value(argv, "--pids-limit") == "64"
    assert flag_value(argv, "--volume") == f"{tmp_path}:/task:ro"
    assert flag_value(argv, "--tmpfs").startswith("/tmp:rw,size=")
    assert "--privileged" not in argv
    assert argv[argv.index("img:1") + 1 :][:2] == ["bash", "-c"]


def test_staged_copy_becomes_readable_but_not_writable_by_others(tmp_path: Path) -> None:
    folder = tmp_path / "staged"
    (folder / "repo").mkdir(parents=True)
    secret = folder / "repo" / "a.py"
    secret.write_text("x")
    for path in (folder, folder / "repo"):
        path.chmod(0o700)
    secret.chmod(0o600)
    make_readable_by_container(folder)
    assert (folder / "repo").stat().st_mode & 0o777 == 0o755
    assert secret.stat().st_mode & 0o777 == 0o644


def test_image_comes_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", f"{FAKE}:{os.environ['PATH']}")
    monkeypatch.setenv("PATCHBENCH_IMAGE", "custom:2")
    assert DockerExecutor().image == "custom:2"
    monkeypatch.delenv("PATCHBENCH_IMAGE")
    assert DockerExecutor().image == DEFAULT_IMAGE


def test_missing_docker_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="docker CLI"):
        DockerExecutor()


@pytest.fixture
def fake_docker(monkeypatch: pytest.MonkeyPatch) -> DockerExecutor:
    monkeypatch.setenv("PATH", f"{FAKE}:{os.environ['PATH']}")
    return DockerExecutor()


@pytest.mark.parametrize(
    ("task_id", "submission", "verdict"),
    [
        ("merge-intervals", "gold", Verdict.RESOLVED),
        ("merge-intervals", "malformed", Verdict.PATCH_FAILED),
        ("slugify", "partial", Verdict.PARTIAL),
        ("money-rounding", "empty", Verdict.UNRESOLVED),
    ],
)
def test_staging_and_script_through_a_fake_docker(
    fake_docker: DockerExecutor, task_id: str, submission: str, verdict: Verdict
) -> None:
    """Checks staging, permissions, the container command and the eval script paths.

    The fake docker gives no isolation; it only proves the executor hands the
    container a working setup. Isolation is tested with real Docker below.
    """
    task = load_task(FIXTURES / task_id)
    result = evaluate(task, task.submission(submission), fake_docker, timeout=60)
    assert result.verdict == verdict
    assert "sandbox" in result.executor


def test_timeout_force_removes_the_container(
    fake_docker: DockerExecutor, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    real_run = subprocess.run

    def fake_run(argv: list[str], **kwargs: object) -> object:
        calls.append(argv)
        if argv[1] == "run":
            # Python hands back bytes here even when text=True was requested.
            raise subprocess.TimeoutExpired(argv, 1.0, output=b"partial output")
        return real_run(["true"])

    monkeypatch.setattr(subprocess, "run", fake_run)
    task = load_task(FIXTURES / "money-rounding")
    result = evaluate(task, task.submission("hang"), fake_docker, timeout=1)
    assert result.verdict == Verdict.TIMEOUT
    assert result.log_tail == "partial output"
    name = calls[0][calls[0].index("--name") + 1]
    assert calls[1] == ["docker", "rm", "--force", name]


# Real Docker (CI job "docker", or `make test-docker`) --------------------------


@pytest.mark.docker
def test_docker_bench_matches_every_expected_verdict() -> None:
    rows = bench(FIXTURES, DockerExecutor(), timeout=10)
    assert [(r.result.task_id, r.result.submission) for r in rows if not r.matches] == []
    assert len(rows) == 11


@pytest.mark.docker
def test_sandbox_isolation_properties(tmp_path: Path) -> None:
    """A task whose 'fix' tests assert the sandbox: they can only pass inside it."""
    root = tmp_path / "isolation"
    (root / "repo" / "tests").mkdir(parents=True)
    (root / "repo" / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n')
    (root / "repo" / "tests" / "test_base.py").write_text("def test_base():\n    assert True\n")
    issue = textwrap.dedent("""
        import os, socket, subprocess, pytest

        def test_no_network():
            with pytest.raises(OSError):
                socket.create_connection(("1.1.1.1", 53), timeout=3)

        def test_not_root():
            assert os.getuid() != 0

        def test_root_filesystem_is_read_only():
            with pytest.raises(OSError):
                open("/usr/local/evil", "w")

        def test_task_mount_is_read_only():
            with pytest.raises(OSError):
                open("/task/evil", "w")

        def test_process_count_is_limited():
            procs = []
            with pytest.raises(OSError):
                for _ in range(500):
                    procs.append(subprocess.Popen(["sleep", "30"]))
            for p in procs:
                p.kill()
    """).lstrip()
    diff = subprocess.run(
        ["git", "diff", "--no-index", "/dev/null", "-"], input=issue, capture_output=True, text=True
    ).stdout
    diff = diff.replace("b/-", "b/tests/test_issue.py").replace("a/-", "a/tests/test_issue.py")
    (root / "test.patch").write_text(diff)
    (root / "submissions").mkdir()
    (root / "submissions" / "none.patch").write_text("")
    ids = [
        "no_network",
        "not_root",
        "root_filesystem_is_read_only",
        "task_mount_is_read_only",
        "process_count_is_limited",
    ]
    (root / "task.json").write_text(
        '{"id": "isolation", "problem_statement": "sandbox properties", '
        '"fail_to_pass": [' + ", ".join(f'"tests/test_issue.py::test_{i}"' for i in ids) + "], "
        '"pass_to_pass": ["tests/test_base.py::test_base"]}'
    )
    task = load_task(root)
    result = evaluate(task, task.submission("none"), DockerExecutor(), timeout=60)
    assert result.verdict == Verdict.RESOLVED, result.log_tail


@pytest.mark.docker
def test_timeout_removes_the_container() -> None:
    task = load_task(FIXTURES / "money-rounding")
    result = evaluate(task, task.submission("hang"), DockerExecutor(), timeout=3)
    assert result.verdict == Verdict.TIMEOUT
    left = subprocess.run(
        ["docker", "ps", "--all", "--quiet", "--filter", "name=patchbench-"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert left.stdout.strip() == ""
