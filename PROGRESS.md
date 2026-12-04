# Progress

## Current phase

Milestone 1 (evaluation core) is complete. Milestone 2 (Docker sandbox) is implemented and
unit tested; its real-Docker tests have not run yet and are the first job of CI.

## Implemented

- Task, submission and result models; three fixture tasks with gold and broken submissions.
- Shared eval script with sentinels, pytest `-rA` parser, SWE-bench grading.
- Local executor (trusted fixtures only) with process-group timeout.
- Docker executor: no network, non-root, no capabilities, read-only root, read-only task
  mount, memory/CPU/pids limits, forced removal on timeout.
- `patchbench run` and `patchbench bench`; the Milestone 1 gate passes (11/11).
- CI: checks on Python 3.11-3.13, local bench, Docker sandbox tests and Docker bench.

## Not started

Milestones 3 to 6: task sources (git history, GitHub, SWE-bench Lite), the service
(FastAPI, Celery, RabbitMQ), the web UI and a tagged release.
