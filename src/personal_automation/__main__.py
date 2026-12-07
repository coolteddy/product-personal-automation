import logging

from .app import run
from .config import Settings


def main() -> None:
    """Load runtime settings and run the mock monitoring service."""
    logging.basicConfig(level=logging.INFO)
    try:
        settings = Settings.from_env()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    try:
        run(settings)
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
