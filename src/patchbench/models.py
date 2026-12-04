"""Tasks, submissions and results.

A task is a repository snapshot plus an issue: the tests that must start
passing (FAIL_TO_PASS), the tests that must keep passing (PASS_TO_PASS), and a
test patch that adds the new tests. A submission is a patch that claims to fix
the issue. Fixture tasks live on disk as::

    fixtures/<task-id>/
        task.json            id, problem statement, FAIL_TO_PASS, PASS_TO_PASS
        repo/                the repository before the fix
        test.patch           adds the tests that expose the issue
        submissions/*.patch  candidate fixes, including the gold one
        expected.json        the verdict each submission must receive
"""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Verdict(StrEnum):
    RESOLVED = "resolved"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"
    PATCH_FAILED = "patch_failed"
    TEST_PATCH_FAILED = "test_patch_failed"
    TIMEOUT = "timeout"
    ERROR = "error"


class TestStatus(StrEnum):
    __test__ = False  # not a pytest test class
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")
    problem_statement: str = Field(min_length=1)
    fail_to_pass: list[str] = Field(min_length=1)
    pass_to_pass: list[str] = Field(default_factory=list)
    gold_submission: str = "gold"
    root: Path = Path(".")

    @field_validator("fail_to_pass", "pass_to_pass")
    @classmethod
    def _node_ids(cls, value: list[str]) -> list[str]:
        for node in value:
            if "::" not in node or node.startswith("/") or ".." in node:
                raise ValueError(f"test ids must be relative pytest node ids, got {node!r}")
        if len(set(value)) != len(value):
            raise ValueError("test ids must be unique")
        return value

    @property
    def repo(self) -> Path:
        return self.root / "repo"

    @property
    def test_patch(self) -> Path:
        return self.root / "test.patch"

    def submission(self, name: str) -> Path:
        return self.root / "submissions" / f"{name}.patch"

    def submissions(self) -> list[str]:
        return sorted(p.stem for p in (self.root / "submissions").glob("*.patch"))

    def expected(self) -> dict[str, Verdict]:
        path = self.root / "expected.json"
        if not path.is_file():
            return {}
        return {k: Verdict(v) for k, v in json.loads(path.read_text()).items()}


def load_task(root: Path) -> Task:
    data = json.loads((root / "task.json").read_text(encoding="utf-8"))
    task = Task.model_validate({**data, "root": root})
    if set(task.fail_to_pass) & set(task.pass_to_pass):
        raise ValueError(f"{task.id}: a test cannot be both FAIL_TO_PASS and PASS_TO_PASS")
    if not task.repo.is_dir() or not task.test_patch.is_file():
        raise ValueError(f"{task.id}: missing repo/ or test.patch")
    return task


def load_tasks(root: Path) -> list[Task]:
    return [load_task(p) for p in sorted(root.iterdir()) if (p / "task.json").is_file()]


class RunResult(BaseModel):
    task_id: str
    submission: str
    verdict: Verdict
    executor: str
    duration_seconds: float
    tests: dict[str, TestStatus] = Field(default_factory=dict)
    fail_to_pass_passed: int = 0
    pass_to_pass_passed: int = 0
    log_tail: str = ""
