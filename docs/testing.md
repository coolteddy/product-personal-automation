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
