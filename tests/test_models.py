import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from patchbench.models import Task, Verdict, load_task, load_tasks

FIXTURES = Path(__file__).parent.parent / "fixtures"


def test_all_fixture_tasks_load() -> None:
    tasks = load_tasks(FIXTURES)
    assert [t.id for t in tasks] == ["merge-intervals", "money-rounding", "slugify"]
    for task in tasks:
        assert task.gold_submission in task.submissions()
        assert task.expected()[task.gold_submission] == Verdict.RESOLVED
        assert set(task.expected()) == set(task.submissions())


def test_paths_resolve_inside_the_task(tmp_path: Path) -> None:
    task = load_task(FIXTURES / "slugify")
    assert task.repo == FIXTURES / "slugify" / "repo"
    assert task.submission("partial").is_file()


def write(tmp_path: Path, **overrides: object) -> Path:
    root = tmp_path / "t"
    (root / "repo").mkdir(parents=True)
    (root / "test.patch").write_text("")
    data = {
        "id": "demo-task",
        "problem_statement": "x",
        "fail_to_pass": ["tests/test_a.py::test_a"],
        "pass_to_pass": ["tests/test_b.py::test_b"],
        **overrides,
    }
    (root / "task.json").write_text(json.dumps(data))
    return root


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"id": "Bad Id"}, "id"),
        ({"fail_to_pass": []}, "fail_to_pass"),
        ({"fail_to_pass": ["tests/test_a.py"]}, "node ids"),
        ({"fail_to_pass": ["../escape.py::t"]}, "node ids"),
        ({"fail_to_pass": ["/abs/t.py::t"]}, "node ids"),
        ({"pass_to_pass": ["t.py::a", "t.py::a"]}, "unique"),
        ({"pass_to_pass": ["tests/test_a.py::test_a"]}, "both"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_invalid_tasks_are_rejected(
    tmp_path: Path, overrides: dict[str, object], message: str
) -> None:
    with pytest.raises((ValidationError, ValueError), match=message):
        load_task(write(tmp_path, **overrides))


def test_missing_repo_is_rejected(tmp_path: Path) -> None:
    root = write(tmp_path)
    (root / "repo").rmdir()
    with pytest.raises(ValueError, match="missing repo"):
        load_task(root)


def test_expected_is_optional(tmp_path: Path) -> None:
    assert load_task(write(tmp_path)).expected() == {}


def test_task_is_immutable() -> None:
    task = load_task(FIXTURES / "slugify")
    with pytest.raises(ValidationError):
        task.id = "other"  # type: ignore[misc]


def test_model_round_trips_through_json() -> None:
    task = load_task(FIXTURES / "slugify")
    assert Task.model_validate_json(task.model_dump_json()) == task
