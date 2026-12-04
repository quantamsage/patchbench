"""Regenerate the fixture tasks: base repositories, test patches and submissions.

Every patch is produced by `git diff` between a base repository and an edited
copy, so no patch is written by hand. Run from anywhere:

    python scripts/make_fixtures.py
"""

import json
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "fixtures"


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=f", "-c", "user.email=f@f", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def diff_of(base_files: dict, changes: dict) -> str:
    """Unified diff (a/ b/ paths) from base_files to base_files updated with changes (None deletes)."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for rel, text in base_files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "base")
        for rel, text in changes.items():
            p = root / rel
            if text is None:
                p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
        git(root, "add", "-A")
        return git(root, "diff", "--cached")


def d(s):
    return textwrap.dedent(s).lstrip()


PYTEST_CFG = '[tool.pytest.ini_options]\npythonpath = ["."]\n'


def write_task(task_id, statement, base, test_files, f2p, p2p, submissions, expected):
    base = {**base, "pyproject.toml": PYTEST_CFG}
    root = OUT / task_id
    if root.exists():
        shutil.rmtree(root)
    for rel, text in base.items():
        (root / "repo" / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / "repo" / rel).write_text(text)
    (root / "test.patch").write_text(diff_of(base, test_files))
    (root / "submissions").mkdir(parents=True)
    for name, changes in submissions.items():
        text = changes if isinstance(changes, str) else diff_of(base, changes)
        (root / "submissions" / f"{name}.patch").write_text(text)
    (root / "task.json").write_text(
        json.dumps(
            {
                "id": task_id,
                "problem_statement": statement,
                "fail_to_pass": f2p,
                "pass_to_pass": p2p,
                "gold_submission": "gold",
            },
            indent=2,
        )
        + "\n"
    )
    (root / "expected.json").write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n")


# ---------------------------------------------------------------- merge-intervals
iv_base = d('''
    """Merge overlapping closed intervals."""


    def merge(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
        result: list[tuple[int, int]] = []
        for start, end in sorted(intervals):
            if result and start < result[-1][1]:
                result[-1] = (result[-1][0], max(result[-1][1], end))
            else:
                result.append((start, end))
        return result
''')
iv_tests = d("""
    from intervals import merge


    def test_disjoint_intervals_stay_apart():
        assert merge([(5, 6), (1, 2)]) == [(1, 2), (5, 6)]


    def test_overlapping_intervals_merge():
        assert merge([(1, 4), (2, 6), (8, 9)]) == [(1, 6), (8, 9)]
""")
iv_issue = d("""
    from intervals import merge


    def test_touching_intervals_merge():
        assert merge([(1, 2), (2, 3)]) == [(1, 3)]


    def test_chain_of_touching_intervals_merges():
        assert merge([(4, 5), (1, 2), (3, 4), (2, 3)]) == [(1, 5)]
""")
iv_files = {"intervals.py": iv_base, "tests/test_intervals.py": iv_tests}
write_task(
    "merge-intervals",
    "merge() keeps closed intervals that only touch, such as (1, 2) and (2, 3), apart. "
    "Closed intervals that share an endpoint overlap and must merge into (1, 3).",
    iv_files,
    {"tests/test_issue.py": iv_issue},
    [
        "tests/test_issue.py::test_touching_intervals_merge",
        "tests/test_issue.py::test_chain_of_touching_intervals_merges",
    ],
    [
        "tests/test_intervals.py::test_disjoint_intervals_stay_apart",
        "tests/test_intervals.py::test_overlapping_intervals_merge",
    ],
    {
        "gold": {
            "intervals.py": iv_base.replace("start < result[-1][1]", "start <= result[-1][1]")
        },
        "empty": "",
        "wrong": {
            "intervals.py": iv_base.replace(
                '"""Merge overlapping closed intervals."""',
                '"""Merge overlapping closed intervals (sorted by start)."""',
            )
        },
        # Fixes touching intervals but returns the result in reverse order, which
        # breaks both existing tests while every new test (one interval) passes.
        "regression": {
            "intervals.py": iv_base.replace(
                "start < result[-1][1]", "start <= result[-1][1]"
            ).replace("    return result\n", "    return result[::-1]\n")
        },
        "malformed": "--- a/intervals.py\n+++ b/intervals.py\n@@ -1,3 +1,3 @@\n-this line does not exist\n+so the patch cannot apply\n context\n",
    },
    {
        "gold": "resolved",
        "empty": "unresolved",
        "wrong": "unresolved",
        "regression": "unresolved",
        "malformed": "patch_failed",
    },
)

# ---------------------------------------------------------------- slugify
sl_base = d('''
    """URL slugs."""

    import re


    def slugify(text: str) -> str:
        lowered = text.lower()
        return re.sub(r"[^a-z0-9]+", "-", lowered)
''')
sl_tests = d("""
    from slug import slugify


    def test_spaces_become_dashes():
        assert slugify("hello world") == "hello-world"


    def test_runs_of_punctuation_collapse():
        assert slugify("a, b & c") == "a-b-c"
""")
sl_issue = d("""
    from slug import slugify


    def test_accents_are_transliterated():
        assert slugify("Café Déjà Vu") == "cafe-deja-vu"


    def test_no_leading_or_trailing_dashes():
        assert slugify("  -- Hello! --  ") == "hello"
""")
sl_gold = d('''
    """URL slugs."""

    import re
    import unicodedata


    def slugify(text: str) -> str:
        ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
        lowered = ascii_text.lower()
        return re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
''')
write_task(
    "slugify",
    'slugify() drops accented letters instead of transliterating them ("Café" gives "caf-") '
    "and leaves dashes at the start and end of the slug.",
    {"slug.py": sl_base, "tests/test_slug.py": sl_tests},
    {"tests/test_issue.py": sl_issue},
    [
        "tests/test_issue.py::test_accents_are_transliterated",
        "tests/test_issue.py::test_no_leading_or_trailing_dashes",
    ],
    [
        "tests/test_slug.py::test_spaces_become_dashes",
        "tests/test_slug.py::test_runs_of_punctuation_collapse",
    ],
    {
        "gold": {"slug.py": sl_gold},
        "empty": "",
        # Strips the dashes but does not transliterate: one of two failing tests fixed.
        "partial": {
            "slug.py": sl_base.replace(
                'return re.sub(r"[^a-z0-9]+", "-", lowered)',
                'return re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")',
            )
        },
    },
    {"gold": "resolved", "empty": "unresolved", "partial": "partial"},
)

# ---------------------------------------------------------------- money-rounding
mo_base = d('''
    """Money rounding for invoices."""


    def round_money(amount: str, places: int = 2) -> str:
        return f"{round(float(amount), places):.{places}f}"
''')
mo_tests = d("""
    from money import round_money


    def test_whole_amounts_get_two_places():
        assert round_money("12") == "12.00"
""")
mo_issue = d("""
    from money import round_money


    def test_halves_round_up():
        assert round_money("0.125") == "0.13"


    def test_no_binary_float_error():
        assert round_money("2.675") == "2.68"
""")
mo_gold = d('''
    """Money rounding for invoices."""

    from decimal import ROUND_HALF_UP, Decimal


    def round_money(amount: str, places: int = 2) -> str:
        quantum = Decimal(1).scaleb(-places)
        return str(Decimal(amount).quantize(quantum, rounding=ROUND_HALF_UP))
''')
mo_hang = mo_base.replace(
    '    return f"{round(float(amount), places):.{places}f}"',
    "    while True:  # never returns\n        pass",
)
write_task(
    "money-rounding",
    'round_money() uses binary floats and Python\'s round-half-to-even, so "2.675" becomes '
    '"2.67" and "0.125" becomes "0.12". Invoices must round half up on exact decimal values.',
    {"money.py": mo_base, "tests/test_money.py": mo_tests},
    {"tests/test_issue.py": mo_issue},
    [
        "tests/test_issue.py::test_halves_round_up",
        "tests/test_issue.py::test_no_binary_float_error",
    ],
    ["tests/test_money.py::test_whole_amounts_get_two_places"],
    {"gold": {"money.py": mo_gold}, "empty": "", "hang": {"money.py": mo_hang}},
    {"gold": "resolved", "empty": "unresolved", "hang": "timeout"},
)
print("fixtures written:", sorted(p.name for p in OUT.iterdir()))
