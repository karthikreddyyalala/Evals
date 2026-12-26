# Local installation and release verification

Evals runs as a local Python package or as an offline CLI container. Studio
is a separate loopback-only interface. Neither option creates a hosted
service, user accounts, or shared run storage.

## Install and run

Use Python 3.10 or newer. From the checkout:

```sh
python -m venv .venv
# Activate .venv using your shell's command, then:
python -m pip install .
ky-evals --help
ky-evals-studio --port 8765
```

Open http://127.0.0.1:8765/dashboard and stop the server with Ctrl+C.
The original `python -m ky_evals` and `python -m ky_evals.studio`
commands still work.

## Verify a distributable wheel

```sh
python -m unittest discover -v
python -m pip wheel --no-deps --wheel-dir dist .
python scripts/verify_wheel.py dist/ky_evals-0.3.0rc8-py3-none-any.whl
```

Use the actual built filename if the version changes. The verification script
installs that wheel without an index or dependencies in a temporary virtual
environment outside the checkout. It checks the CLI's normal, regression,
and invalid-input exit codes, verifies package dependencies and MIT license metadata, starts the
installed Studio on a random loopback port, visits six pages, four
JavaScript routes, the stylesheet and two bundled fonts, and checks the clean-run policy. The JSON result records
the wheel hash, size and observed results.

The HTTP integration tests also exercise 36 concurrent submissions with six
workers for clean, forbidden-tool and slow-response cases. They assert each
response belongs to the submitted experiment, check local origin restrictions
and body limits, and reject ambiguous HTTP framing. They are not a production
load test or a penetration test. The optional browser tests require Chrome
or Chromium and ChromeDriver.

## Offline CLI container

A multi-stage Dockerfile builds the package wheel and copies it into a
minimal Python runtime. It runs with UID/GID 10001, no exposed port, and
launches the installed CLI in isolated Python mode. Build the image with
Docker or a compatible engine.

```sh
docker build -t evals-local .
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges evals-local plan --goal "Test my RAG" --k 3
```

Replay the included synthetic dataset (the strict release gate intentionally
blocks it):

```sh
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges -v "$PWD/examples:/examples:ro" \
  evals-local run --strict /examples/suite.json /examples/cases.jsonl \
  /examples/base.jsonl /examples/new.jsonl
```

Use a read-only mount for recorded data and capture JSON from stdout on the
host. Exit 0 passes, exit 1 blocks, and exit 2 indicates an invalid input.
The image is intentionally for offline evaluations. Use the local Python
installation instead for trusted adapters, Studio, or live provider requests.
The default multi-platform Python 3.12-slim image is pinned to its OCI index
digest; the build-stage setuptools wheel is pinned by version and SHA-256 in
`docker-build-requirements.txt`. Update both deliberately when applying security
updates, and rerun the release checks. There are no application runtime
dependencies. The build stage needs internet for the base image and pinned
build tool; the runtime stage installs only the built local wheel. This pins
inputs but does not promise bit-identical Docker builds on every platform.

CI probes the running container, rather than assuming its flags were honored.
It checks UID/GID 10001, isolated Python, the installed package location, a
read-only root and working directory, a loopback-only network namespace, zero
effective/permitted/bounding capabilities, and no new privileges. Then it
validates the normal plan output and the blocked and invalid CLI exit codes.

## Security and release boundary

Studio binds to IPv4 loopback and restricts Host and Origin. It is not
authenticated or designed for remote access. Do not expose it with
`--network host`, a public reverse proxy, or a port-forwarding tunnel.
Its form size limit and security headers are useful local safeguards, not
substitutes for a public-service security architecture.

The Docker-specific smoke test is defined in CI. A Docker build requires a
working Docker engine; neither wheel verification nor an alternative Linux
namespace runtime proves Docker itself executed the image. Distribution is a
separate release step. Confirm the license and data redistribution terms, CI
results, and registry ownership before publication. Version 0.3.0rc8 is a
release candidate, not a tagged stable release.
