"""Command-line interface.

``run`` exits 0 when the submission resolves the task and 1 otherwise.
``bench`` exits 0 when every fixture submission gets its expected verdict
and 1 when any does not. Both exit 2 when the inputs cannot be used.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from patchbench import __version__
from patchbench.executors import Executor, LocalExecutor
from patchbench.models import Verdict, load_task
from patchbench.runner import bench as run_bench
from patchbench.runner import evaluate

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2
app = typer.Typer(add_completion=False, no_args_is_help=True, help=__doc__)


def make_executor(name: str) -> Executor:
    if name == "local":
        typer.echo(
            "note: the local executor is not a sandbox; use it for trusted fixtures only", err=True
        )
        return LocalExecutor()
    if name == "docker":
        from patchbench.docker_executor import DockerExecutor

        return DockerExecutor()
    raise typer.BadParameter("executor must be 'local' or 'docker'")


@app.command()
def version() -> None:
    """Print the patchbench version."""
    typer.echo(__version__)


@app.command()
def run(
    task_dir: Annotated[Path, typer.Argument(help="Task folder containing task.json.")],
    submission: Annotated[str, typer.Argument(help="Submission name or path to a .patch file.")],
    executor: Annotated[str, typer.Option(help="local or docker")] = "local",
    timeout: Annotated[float, typer.Option(min=1)] = 60.0,
    json_out: Annotated[
        bool, typer.Option("--json", help="Print the full result as JSON.")
    ] = False,
) -> None:
    """Evaluate one submission against one task."""
    try:
        task = load_task(task_dir)
        path = Path(submission) if submission.endswith(".patch") else task.submission(submission)
        result = evaluate(task, path, make_executor(executor), timeout=timeout)
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(EXIT_ERROR) from exc
    if json_out:
        typer.echo(result.model_dump_json(indent=2))
    else:
        typer.echo(
            f"{task.id} / {result.submission}: {result.verdict.value} "
            f"(FAIL_TO_PASS {result.fail_to_pass_passed}/{len(task.fail_to_pass)}, "
            f"PASS_TO_PASS {result.pass_to_pass_passed}/{len(task.pass_to_pass)}, "
            f"{result.duration_seconds:.1f}s)"
        )
    raise typer.Exit(EXIT_PASS if result.verdict == Verdict.RESOLVED else EXIT_FAIL)


@app.command()
def bench(
    fixtures: Annotated[Path, typer.Argument(help="Folder of fixture tasks.")],
    executor: Annotated[str, typer.Option(help="local or docker")] = "local",
    timeout: Annotated[float, typer.Option(min=1)] = 20.0,
    json_out: Annotated[Path | None, typer.Option("--json", help="Write all results here.")] = None,
) -> None:
    """Run every fixture submission and compare with its expected verdict."""
    if not fixtures.is_dir():
        typer.echo(f"error: not a directory: {fixtures}", err=True)
        raise typer.Exit(EXIT_ERROR)
    try:
        chosen = make_executor(executor)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(EXIT_ERROR) from exc
    rows = run_bench(fixtures, chosen, timeout=timeout)
    typer.echo(f"{'task':<18} {'submission':<12} {'expected':<13} {'actual':<13} {'time':>6}")
    for row in rows:
        r = row.result
        mark = "" if row.matches else "   <-- MISMATCH"
        expected = row.expected.value if row.expected else "-"
        typer.echo(
            f"{r.task_id:<18} {r.submission:<12} {expected:<13} {r.verdict.value:<13} "
            f"{r.duration_seconds:>5.1f}s{mark}"
        )
    mismatches = [row for row in rows if not row.matches]
    used = rows[0].result.executor if rows else executor
    typer.echo(f"{len(rows) - len(mismatches)}/{len(rows)} verdicts as expected ({used})")
    if json_out is not None:
        json_out.write_text(
            json.dumps([row.result.model_dump(mode="json") for row in rows], indent=2)
        )
    raise typer.Exit(EXIT_FAIL if mismatches else EXIT_PASS)
