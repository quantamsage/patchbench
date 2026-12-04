"""Read per-test outcomes from pytest's ``-rA`` short test summary."""

from __future__ import annotations

import re
from collections.abc import Sequence

from patchbench.evalscript import END_TESTS, START_TESTS
from patchbench.models import TestStatus

_LINE = re.compile(r"^(PASSED|FAILED|ERROR|XFAIL|XPASS)\s+(\S+?)(?:\s+-\s+.*)?$")


def extract_test_output(log: str) -> str | None:
    """The output between the start and end sentinels, or None if tests never started."""
    if START_TESTS not in log:
        return None
    section = log.split(START_TESTS, 1)[1]
    return section.split(END_TESTS, 1)[0]


def parse_results(log: str, expected_ids: Sequence[str]) -> dict[str, TestStatus]:
    """Status of each expected test. Tests that never reported count as failed.

    A collection error on a file (``ERROR tests/test_x.py``) marks every
    expected test in that file as an error, since none of them could run.
    """
    section = extract_test_output(log) or ""
    found: dict[str, TestStatus] = {}
    file_errors: set[str] = set()
    for raw in section.splitlines():
        match = _LINE.match(raw.strip())
        if not match:
            continue
        outcome, node = match.groups()
        if outcome == "ERROR" and "::" not in node:
            file_errors.add(node)
            continue
        status = {
            "PASSED": TestStatus.PASSED,
            "XPASS": TestStatus.PASSED,
            "FAILED": TestStatus.FAILED,
            "XFAIL": TestStatus.FAILED,
            "ERROR": TestStatus.ERROR,
        }[outcome]
        # A test can report both a failure and a teardown error: keep the worst.
        if found.get(node) not in (TestStatus.FAILED, TestStatus.ERROR):
            found[node] = status
    results = {}
    for node in expected_ids:
        if node in found:
            results[node] = found[node]
        elif node.split("::", 1)[0] in file_errors:
            results[node] = TestStatus.ERROR
        else:
            results[node] = TestStatus.FAILED
    return results
