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

See the [learning guide](docs/python-learning-guide.md) for the Python walkthrough.

## Optional Phase 2 Tesla polling

The source also supports manually enabled European Fleet API polling through
`/monitor on` and `/monitor off`. Renewable credentials are obtained with
`scripts/tesla-authorize.py` and supplied privately; the app renews access during
enabled monitoring and preserves rotated tokens on the data volume. `/status`
reports authentication health separately from the monitoring switch. An
authentication failure queues one Telegram warning even without a known vehicle
state. A temporary renewal failure that becomes action-required sends one
follow-up asking you to renew authorisation. See the [setup and renewal instructions](docs/deployment.md#authorise-tesla-credentials-on-the-development-machine).
Use a release containing this change before relying on automatic renewal;
v0.2.1 does not provide it. Public CI uses invented data and never contacts Tesla.

## Run a published release

Copy [`.env.example`](.env.example) to `.env` if you haven't created one yet.
Fill in your Telegram bot token, authorised user ID, and authorised chat ID.
Keep `.env` private.

```sh
docker compose -f compose.release.yaml up -d --pull always
docker compose -f compose.release.yaml ps
```

Send `/status` to your bot to check that it replies. To simulate a drive, send
`/mock parked`, `/mode loan`, `/mock driving`, and `/mock parked` in order.
Leave the end alert unacknowledged to see a reminder after about 60 seconds.
Tap **Acknowledge** on the alert or reminder to stop repeats. Send `/mode normal`
when you're done.

GitHub Actions tests the code and validates Docker builds. Version tags publish
an image to GHCR for both AMD64 and ARM64. Use `compose.yaml` for local builds
and `compose.release.yaml` to run the published version.

To upgrade, set `AUTOMATION_IMAGE_TAG=v0.1.1` in your local `.env`, substituting
the published version you want. Run
`docker compose -f compose.release.yaml config --images` to check the selected
image, then rerun the `up` command above. If the setting is blank or omitted,
Compose uses the default version in `compose.release.yaml`.

Use the same Compose project name to keep your SQLite volume when switching
between the two Compose files. Running both from the same checkout uses the
same project name by default. If you rename or move the checkout, pass the
original name with `docker compose -p <original-project-name>`.

## Phase 1 scope

- Python 3.12+ with type hints and a small, modular codebase.
- Mock `PARKED`, `DRIVING`, and `UNKNOWN` observations; no Tesla Fleet API.
- Durable transition, alert, retry, acknowledgement, and Telegram update state.
- Authorisation of both Telegram user ID and chat ID.
- UTC storage and scheduling, with `Europe/London` display times.
- Automated tests and Docker images for `linux/amd64` and `linux/arm64`.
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
