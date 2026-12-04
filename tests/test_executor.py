import json
import os
import signal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from patchbench.cli import app
from patchbench.executors import LocalExecutor
from patchbench.models import RunResult, Verdict, load_task
from patchbench.runner import bench, evaluate

FIXTURES = Path(__file__).parent.parent / "fixtures"
runner = CliRunner()


def test_fixture_gate_every_verdict_as_expected() -> None:
    """PLAN.md gate: gold resolves, the base (empty patch) fails, broken ones get their verdict."""
    rows = bench(FIXTURES, LocalExecutor(), timeout=5)
    mismatches = [
        (r.result.task_id, r.result.submission, r.expected, r.result.verdict)
        for r in rows
        if not r.matches
    ]
    assert mismatches == []
    assert len(rows) == 11
    golds = [r.result for r in rows if r.result.submission == "gold"]
    assert {g.verdict for g in golds} == {Verdict.RESOLVED}


def test_result_details_for_a_partial_fix() -> None:
    task = load_task(FIXTURES / "slugify")
    result = evaluate(task, task.submission("partial"), LocalExecutor(), timeout=30)
    assert result.verdict == Verdict.PARTIAL
    assert result.fail_to_pass_passed == 1
    assert result.pass_to_pass_passed == 2
    assert result.tests["tests/test_issue.py::test_no_leading_or_trailing_dashes"] == "passed"
    assert result.tests["tests/test_issue.py::test_accents_are_transliterated"] == "failed"
    assert "not a sandbox" in result.executor


def processes_in_patchbench_workdirs() -> list[int]:
    """PIDs whose working directory is a patchbench temporary folder (Linux /proc)."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cwd = os.readlink(entry / "cwd")
        except OSError:
            continue
        if "/patchbench-" in cwd:
            found.append(int(entry.name))
    return found


def test_timeout_kills_the_whole_process_group() -> None:
    # If only the shell were killed, pytest would live on holding the output
    # pipe and the executor would never return. Run it in a thread with a
    # deadline so that failure shows up as a test failure, not a hung suite.
    import threading

    task = load_task(FIXTURES / "money-rounding")
    results: list[RunResult] = []
    worker = threading.Thread(
        target=lambda: results.append(
            evaluate(task, task.submission("hang"), LocalExecutor(), timeout=2)
        ),
        daemon=True,
    )
    worker.start()
    worker.join(timeout=30)
    if worker.is_alive():
        for pid in processes_in_patchbench_workdirs():
            os.kill(pid, signal.SIGKILL)
        pytest.fail("executor did not return after its timeout: child processes survived")
    result = results[0]
    assert result.verdict == Verdict.TIMEOUT
    assert result.duration_seconds < 10
    assert processes_in_patchbench_workdirs() == []


def test_fixture_folder_is_never_modified() -> None:
    task = load_task(FIXTURES / "merge-intervals")
    before = (task.repo / "intervals.py").read_text()
    evaluate(task, task.submission("gold"), LocalExecutor(), timeout=30)
    assert (task.repo / "intervals.py").read_text() == before
    assert not (task.repo / "tests" / "test_issue.py").exists()


def test_patch_cannot_write_outside_the_repository(tmp_path: Path) -> None:
    # git apply refuses paths that climb out of the working tree.
    escape = tmp_path / "escape.patch"
    escape.write_text("--- /dev/null\n+++ b/../../outside.txt\n@@ -0,0 +1 @@\n+escaped\n")
    task = load_task(FIXTURES / "merge-intervals")
    assert evaluate(task, escape, LocalExecutor(), timeout=30).verdict == Verdict.PATCH_FAILED


def test_missing_submission_is_an_error() -> None:
    task = load_task(FIXTURES / "slugify")
    with pytest.raises(FileNotFoundError):
        evaluate(task, task.submission("nope"), LocalExecutor(), timeout=5)


# CLI -----------------------------------------------------------------------------


def test_cli_run_resolved_exits_0_and_prints_counts() -> None:
    result = runner.invoke(app, ["run", str(FIXTURES / "merge-intervals"), "gold"])
    assert result.exit_code == 0
    assert "merge-intervals / gold: resolved (FAIL_TO_PASS 2/2, PASS_TO_PASS 2/2" in result.output


def test_cli_run_unresolved_exits_1_with_json() -> None:
    result = runner.invoke(app, ["run", str(FIXTURES / "merge-intervals"), "regression", "--json"])
    assert result.exit_code == 1
    body = json.loads(result.output[result.output.index("{") :])
    assert body["verdict"] == "unresolved"
    # The issue is fixed (both new tests pass) but both old tests now fail.
    assert body["fail_to_pass_passed"] == 2
    assert body["pass_to_pass_passed"] == 0


def test_cli_run_accepts_a_patch_path(tmp_path: Path) -> None:
    patch = tmp_path / "mine.patch"
    patch.write_text((FIXTURES / "slugify" / "submissions" / "gold.patch").read_text())
    assert runner.invoke(app, ["run", str(FIXTURES / "slugify"), str(patch)]).exit_code == 0


@pytest.mark.parametrize(
    "args",
    [
        ["run", "fixtures/missing-task", "gold"],
        ["run", str(FIXTURES / "slugify"), "nope"],
        ["bench", "fixtures/nowhere"],
        ["run", str(FIXTURES / "slugify"), "gold", "--executor", "vm"],
    ],
)
def test_cli_errors_exit_2(args: list[str]) -> None:
    assert runner.invoke(app, args).exit_code == 2


def test_cli_bench_writes_json_and_exits_0(tmp_path: Path) -> None:
    out = tmp_path / "results.json"
    result = runner.invoke(app, ["bench", str(FIXTURES), "--timeout", "3", "--json", str(out)])
    assert result.exit_code == 0, result.output
    assert "11/11 verdicts as expected" in result.output
    assert len(json.loads(out.read_text())) == 11


def test_cli_bench_reports_mismatch_and_exits_1(tmp_path: Path) -> None:
    fixtures = tmp_path / "fx"
    import shutil

    shutil.copytree(FIXTURES / "slugify", fixtures / "slugify")
    (fixtures / "slugify" / "expected.json").write_text(
        json.dumps({"gold": "resolved", "empty": "unresolved", "partial": "resolved"})
    )
    result = runner.invoke(app, ["bench", str(fixtures)])
    assert result.exit_code == 1
    assert "<-- MISMATCH" in result.output
    assert "2/3 verdicts as expected" in result.output


def test_version() -> None:
    import patchbench

    assert runner.invoke(app, ["version"]).output.strip() == patchbench.__version__


def test_cli_docker_executor_through_fake_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Path(__file__).parent / "fake_docker"
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    result = runner.invoke(app, ["run", str(FIXTURES / "slugify"), "gold", "--executor", "docker"])
    assert result.exit_code == 0, result.output
    assert "resolved" in result.output


def test_cli_bench_without_docker_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    result = runner.invoke(app, ["bench", str(FIXTURES), "--executor", "docker"])
    assert result.exit_code == 2
    assert "docker CLI" in result.output
