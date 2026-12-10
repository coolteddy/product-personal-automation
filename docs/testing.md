# Testing Strategy

## Running the suite

Install the project in a Python 3.12+ virtual environment and run the checks.

```sh
python -m pip install -e '.[test,quality]'
python -m pytest -q
ruff check src tests
mypy
```

The [monitoring tests](../tests/test_monitoring.py) use temporary SQLite files,
synthetic samples and a fake Telegram client. They cover privacy with recording
off, zero-distance journeys, promotion across restart, replay, stale telemetry,
missing start data, rate limiting, reminder deadlines, acknowledgement,
supersession, retention and London display time.

The [Telegram tests](../tests/test_telegram.py) cover authorised commands, wrong
user and chat IDs, HTTP response parsing, rate-limit hints and cursor persistence
after reopening SQLite. The monitoring suite also checks wrong-user and
wrong-chat acknowledgement callbacks.

Further verification includes the live Bot API, container smoke tests and a
process-level crash between Telegram accepting a send and SQLite recording it.

The [authorisation-helper tests](../tests/test_tesla_authorize.py) use synthetic
credentials and stub the HTTP exchange. They verify callback state checks,
missing refresh tokens, invalid expiry, credential-injection rejection, private
errors, env preservation, mode 0600 and cleanup after a failed atomic replacement.
Run `ruff check scripts/tesla-authorize.py` and
`mypy scripts/tesla-authorize.py --check-untyped-defs` alongside the usual checks.
Browser consent, refresh grants and OCI credential transfer need separate live
verification; these offline tests do not exercise them.

The [token-lifecycle tests](../tests/test_tesla_auth.py) exercise the real manager
and HTTP adapter with fake endpoints: renewal before expiry, rotated-token reuse
after restart, changed bootstrap settings, permanent rejection, temporary and
rate-limit failures, malformed grants, atomic-save failure and private errors.
SQLite/Telegram integration tests verify one warning per incident across restart,
transport retries, recovery, an open journey preserved during login failure and
no credential/vehicle requests with monitoring off. Configuration tests cover
all-or-none refresh settings and aware expiry. Real Tesla token grants and
movement detection remain separate live verification steps.

Authentication escalation tests verify one follow-up from temporary renewal
failure to action-required login failure, durable Telegram retry deadlines,
deduplication across restarts/status changes, reset after recovery and additive
migration of the earlier authentication table.
