# Sandbox image for evaluating untrusted patches: Python, git and pytest, run as
# an unprivileged user. Built by `make test-docker` and in CI.
FROM python:3.12-slim-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir pytest==9.2.0 \
 && useradd --uid 10001 --create-home runner
USER runner
WORKDIR /home/runner
