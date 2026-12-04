"""The script that applies a submission and runs the task's tests.

Every executor runs the same generated script, so a verdict never depends on
which executor produced it. Sentinel lines in the output tell the grader which
stage was reached: a patch that cannot apply is reported as such, never as
"tests failed".
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence

PATCH_APPLIED = ">>>>> PATCH APPLIED"
PATCH_FAILED = ">>>>> PATCH APPLY FAILED"
TEST_PATCH_FAILED = ">>>>> TEST PATCH APPLY FAILED"
START_TESTS = ">>>>> START TESTS"
END_TESTS = ">>>>> END TESTS"


def eval_script(
    test_ids: Sequence[str],
    *,
    repo: str,
    submission: str,
    test_patch: str,
    python: str = "python",
) -> str:
    """A bash script for one evaluation. Every path and test id is shell-quoted."""
    if not test_ids:
        raise ValueError("at least one test id is required")
    q = shlex.quote
    tests = " ".join(q(t) for t in test_ids)
    return f"""#!/usr/bin/env bash
set -uo pipefail
cd {q(repo)} || exit 2

# An empty submission changes nothing; git apply would reject it as "no valid patches".
if [ -s {q(submission)} ]; then
  if ! git apply --verbose {q(submission)} 2>&1; then
    echo "{PATCH_FAILED}"
    exit 3
  fi
fi
echo "{PATCH_APPLIED}"

if ! git apply --verbose {q(test_patch)} 2>&1; then
  echo "{TEST_PATCH_FAILED}"
  exit 4
fi

echo "{START_TESTS}"
{q(python)} -m pytest -rA -p no:cacheprovider -q {tests} 2>&1
code=$?
echo "{END_TESTS} rc=$code"
"""
