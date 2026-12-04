"""SWE-bench grading: a pure function of the task, the parsed results and how the run ended.

- resolved: every FAIL_TO_PASS test passes and every PASS_TO_PASS test still passes;
- partial: every PASS_TO_PASS test passes and some, but not all, FAIL_TO_PASS tests pass;
- unresolved: anything else that ran, including a fix that breaks a test that used to pass.

This follows SWE-bench's own resolution rules (RESOLVED_FULL, RESOLVED_PARTIAL,
RESOLVED_NO). A patch that cannot apply, a broken test patch, a timeout and an
infrastructure error are reported as distinct verdicts, not folded into
"unresolved".
"""

from __future__ import annotations

from dataclasses import dataclass

from patchbench.evalscript import PATCH_FAILED, TEST_PATCH_FAILED
from patchbench.models import Task, TestStatus, Verdict
from patchbench.parse import extract_test_output, parse_results


@dataclass(frozen=True)
class Grade:
    verdict: Verdict
    tests: dict[str, TestStatus]
    fail_to_pass_passed: int
    pass_to_pass_passed: int


def grade(task: Task, log: str, *, timed_out: bool = False) -> Grade:
    if timed_out:
        return Grade(Verdict.TIMEOUT, {}, 0, 0)
    if PATCH_FAILED in log:
        return Grade(Verdict.PATCH_FAILED, {}, 0, 0)
    if TEST_PATCH_FAILED in log:
        return Grade(Verdict.TEST_PATCH_FAILED, {}, 0, 0)
    if extract_test_output(log) is None:
        return Grade(Verdict.ERROR, {}, 0, 0)

    tests = parse_results(log, [*task.fail_to_pass, *task.pass_to_pass])
    f2p = sum(tests[t] == TestStatus.PASSED for t in task.fail_to_pass)
    p2p = sum(tests[t] == TestStatus.PASSED for t in task.pass_to_pass)
    all_p2p = p2p == len(task.pass_to_pass)
    if all_p2p and f2p == len(task.fail_to_pass):
        verdict = Verdict.RESOLVED
    elif all_p2p and f2p > 0:
        verdict = Verdict.PARTIAL
    else:
        verdict = Verdict.UNRESOLVED
    return Grade(verdict, tests, f2p, p2p)
