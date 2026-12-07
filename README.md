# Personal Automation Platform

`product-personal-automation` is a public, open-source learning and portfolio
project for building small personal automation services in Python. The first
phase is a Tesla driving-state notifier that uses **mock vehicle data only**.
Normal Mode offers opt-in journey history. Loan Monitoring records journeys and sends Telegram alerts with acknowledgement and reminders. SQLite stores journeys and pending alerts.

## Quick start

With Python 3.12 or newer, install the package and development tools in a virtual environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test,quality]'
python -m pytest -q
ruff check src tests
mypy
```

See the [learning guide](docs/python-learning-guide.md) for local mock service settings. Container and public CI work is planned.

## Phase 1 scope

- Python 3.12+ with type hints and a small, modular codebase.
- Mock `PARKED`, `DRIVING`, and `UNKNOWN` observations; no Tesla Fleet API.
- Durable transition, alert, retry, acknowledgement, and Telegram update state.
- Authorisation of both Telegram user ID and chat ID.
- UTC storage and scheduling, with `Europe/London` display times.
- Automated tests and portable containers for macOS, Ubuntu, `linux/amd64`, and
  `linux/arm64` after Stage 2 approval.
- No credentials, personal identifiers, vehicle identifiers, real locations,
  or infrastructure details in source control or public CI.

## Documentation

- [Architecture](docs/architecture.md)
- [Diagrams](docs/diagrams.md)
- [Implementation plan](docs/implementation-plan.md)
- [Python learning guide](docs/python-learning-guide.md)
- [Testing strategy](docs/testing.md)
- [Deployment design](docs/deployment.md)
- [Security and threat model](docs/security.md)
- [Architecture decisions](docs/decisions/)

## Repository structure

- `src/personal_automation/` contains the service.
- `tests/` contains offline pytest scenarios.
- `docs/` contains the design, learning guide and operating plans.
- `pyproject.toml` defines installation and developer tooling.
