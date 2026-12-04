import subprocess
import sys
from pathlib import Path

import pytest

from patchbench.evalscript import (
    END_TESTS,
    PATCH_APPLIED,
    PATCH_FAILED,
    START_TESTS,
    TEST_PATCH_FAILED,
    eval_script,
)
from patchbench.grading import grade
from patchbench.models import Task, TestStatus, Verdict
from patchbench.parse import extract_test_output, parse_results

TASK = Task(
    id="demo",
    problem_statement="x",
    fail_to_pass=["tests/test_issue.py::test_a", "tests/test_issue.py::test_b"],
    pass_to_pass=["tests/test_old.py::test_c"],
)


def log(*lines: str) -> str:
    return "\n".join([PATCH_APPLIED, START_TESTS, *lines, f"{END_TESTS} rc=0"])


@pytest.mark.parametrize(
    ("lines", "verdict", "f2p", "p2p"),
    [
        (
            [
                "PASSED tests/test_issue.py::test_a",
                "PASSED tests/test_issue.py::test_b",
                "PASSED tests/test_old.py::test_c",
            ],
            Verdict.RESOLVED,
            2,
            1,
        ),
        (
            [
                "PASSED tests/test_issue.py::test_a",
                "FAILED tests/test_issue.py::test_b - assert 1 == 2",
                "PASSED tests/test_old.py::test_c",
            ],
            Verdict.PARTIAL,
            1,
            1,
        ),
        (
            [
                "FAILED tests/test_issue.py::test_a",
                "FAILED tests/test_issue.py::test_b",
                "PASSED tests/test_old.py::test_c",
            ],
            Verdict.UNRESOLVED,
            0,
            1,
        ),
        # Fixes the issue but breaks an old test: SWE-bench counts this as not resolved.
        (
            [
                "PASSED tests/test_issue.py::test_a",
                "PASSED tests/test_issue.py::test_b",
                "FAILED tests/test_old.py::test_c",
            ],
            Verdict.UNRESOLVED,
            2,
            0,
        ),
        # Partial fix plus a regression is also unresolved, not partial.
        (
            [
                "PASSED tests/test_issue.py::test_a",
                "FAILED tests/test_issue.py::test_b",
                "FAILED tests/test_old.py::test_c",
            ],
            Verdict.UNRESOLVED,
            1,
            0,
        ),
        # Tests that never report count as failed.
        (["PASSED tests/test_old.py::test_c"], Verdict.UNRESOLVED, 0, 1),
    ],
)
def test_swe_bench_verdicts(lines: list[str], verdict: Verdict, f2p: int, p2p: int) -> None:
    result = grade(TASK, log(*lines))
    assert (result.verdict, result.fail_to_pass_passed, result.pass_to_pass_passed) == (
        verdict,
        f2p,
        p2p,
    )


@pytest.mark.parametrize(
    ("text", "timed_out", "verdict"),
    [
        (PATCH_FAILED, False, Verdict.PATCH_FAILED),
        (f"{PATCH_APPLIED}\n{TEST_PATCH_FAILED}", False, Verdict.TEST_PATCH_FAILED),
        (PATCH_APPLIED, False, Verdict.ERROR),
        ("", True, Verdict.TIMEOUT),
        (log("PASSED tests/test_issue.py::test_a"), True, Verdict.TIMEOUT),
    ],
)
def test_runs_that_did_not_finish_have_their_own_verdicts(
    text: str, timed_out: bool, verdict: Verdict
) -> None:
    result = grade(TASK, text, timed_out=timed_out)
    assert result.verdict == verdict
    assert result.tests == {}


def test_file_collection_error_marks_its_tests_as_errors() -> None:
    results = parse_results(
        log(
            "ERROR tests/test_issue.py - ImportError: cannot import name 'x'",
            "PASSED tests/test_old.py::test_c",
        ),
        TASK.fail_to_pass + TASK.pass_to_pass,
    )
    assert results == {
        "tests/test_issue.py::test_a": TestStatus.ERROR,
        "tests/test_issue.py::test_b": TestStatus.ERROR,
        "tests/test_old.py::test_c": TestStatus.PASSED,
    }


def test_teardown_error_after_pass_counts_as_error() -> None:
    results = parse_results(
        log(
            "PASSED tests/test_old.py::test_c", "ERROR tests/test_old.py::test_c - teardown failed"
        ),
        ["tests/test_old.py::test_c"],
    )
    assert results["tests/test_old.py::test_c"] == TestStatus.ERROR


def test_failure_is_not_overwritten_by_a_later_pass_line() -> None:
    results = parse_results(
        log("FAILED tests/test_old.py::test_c - boom", "PASSED tests/test_old.py::test_c"),
        ["tests/test_old.py::test_c"],
    )
    assert results["tests/test_old.py::test_c"] == TestStatus.FAILED


def test_lines_outside_the_test_section_are_ignored() -> None:
    text = "PASSED tests/test_old.py::test_c\n" + log() + "\nPASSED tests/test_old.py::test_c"
    assert parse_results(text, ["tests/test_old.py::test_c"]) == {
        "tests/test_old.py::test_c": TestStatus.FAILED
    }
    assert extract_test_output("no sentinels") is None


def test_xfail_and_xpass() -> None:
    results = parse_results(
        log("XFAIL tests/t.py::a - reason", "XPASS tests/t.py::b"),
        ["tests/t.py::a", "tests/t.py::b"],
    )
    assert results == {"tests/t.py::a": TestStatus.FAILED, "tests/t.py::b": TestStatus.PASSED}


def test_parser_reads_real_pytest_output(tmp_path: Path) -> None:
    """Run real pytest -rA and parse what it prints, so the format is not just assumed."""
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_real.py").write_text(
        "import pytest\n"
        "def test_ok():\n    assert True\n"
        "def test_bad():\n    assert 1 == 2\n"
        "@pytest.fixture\ndef broken():\n    raise RuntimeError('setup')\n"
        "def test_err(broken):\n    pass\n"
        "@pytest.mark.parametrize('n', [1, 2])\ndef test_param(n):\n    assert n == 1\n"
    )
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-rA", "-p", "no:cacheprovider", "-q", "tests"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    ).stdout
    ids = [
        "tests/test_real.py::test_ok",
        "tests/test_real.py::test_bad",
        "tests/test_real.py::test_err",
        "tests/test_real.py::test_param[1]",
        "tests/test_real.py::test_param[2]",
    ]
    results = parse_results(f"{START_TESTS}\n{out}\n{END_TESTS}", ids)
    assert results == {
        ids[0]: TestStatus.PASSED,
        ids[1]: TestStatus.FAILED,
        ids[2]: TestStatus.ERROR,
        ids[3]: TestStatus.PASSED,
        ids[4]: TestStatus.FAILED,
    }


def test_eval_script_quotes_everything() -> None:
    script = eval_script(
        ["tests/t.py::test_a; rm -rf ~"],
        repo="/work/my repo",
        submission="/w/s.patch",
        test_patch="/w/t.patch",
    )
    assert "'tests/t.py::test_a; rm -rf ~'" in script
    assert "cd '/work/my repo'" in script
    assert PATCH_FAILED in script
    assert TEST_PATCH_FAILED in script


def test_eval_script_needs_tests() -> None:
    with pytest.raises(ValueError, match="test id"):
        eval_script([], repo="/r", submission="/s", test_patch="/t")
