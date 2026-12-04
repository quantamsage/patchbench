"""Evaluate one submission, or every fixture submission against its expected verdict."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from patchbench.executors import Executor
from patchbench.grading import grade
from patchbench.models import RunResult, Task, Verdict, load_tasks


def evaluate(task: Task, submission: Path, executor: Executor, *, timeout: float) -> RunResult:
    if not submission.is_file():
        raise FileNotFoundError(f"submission not found: {submission}")
    output = executor.run(task, submission, timeout)
    result = grade(task, output.log, timed_out=output.timed_out)
    return RunResult(
        task_id=task.id,
        submission=submission.stem,
        verdict=result.verdict,
        executor=executor.name,
        duration_seconds=round(output.duration_seconds, 3),
        tests=result.tests,
        fail_to_pass_passed=result.fail_to_pass_passed,
        pass_to_pass_passed=result.pass_to_pass_passed,
        log_tail="\n".join(output.log.splitlines()[-40:]),
    )


@dataclass(frozen=True)
class BenchRow:
    result: RunResult
    expected: Verdict | None

    @property
    def matches(self) -> bool:
        return self.expected is None or self.result.verdict == self.expected


def bench(fixtures: Path, executor: Executor, *, timeout: float) -> list[BenchRow]:
    rows = []
    for task in load_tasks(fixtures):
        expected = task.expected()
        for name in task.submissions():
            result = evaluate(task, task.submission(name), executor, timeout=timeout)
            rows.append(BenchRow(result, expected.get(name)))
    return rows
