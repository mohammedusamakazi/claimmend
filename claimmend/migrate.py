"""Schema migrations for deployments with more than one process.

`python -m claimmend.migrate upgrade` runs once (a Kubernetes Job, or the Compose app container).
`python -m claimmend.migrate wait` blocks until the database is at the latest revision; app and
worker pods run it first, so they never start against an older schema or migrate concurrently.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.exc import OperationalError

from claimmend.db import engine

ROOT = Path(__file__).resolve().parents[1]


def _config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return config


def at_head() -> bool:
    heads = set(ScriptDirectory.from_config(_config()).get_heads())
    with engine().connect() as connection:
        current = set(MigrationContext.configure(connection).get_current_heads())
    return current == heads


def upgrade(attempts: int = 60) -> None:
    for attempt in range(attempts):
        try:
            command.upgrade(_config(), "head")
            return
        except OperationalError:  # the database is still starting
            if attempt == attempts - 1:
                raise
            time.sleep(2)


def wait(timeout: float = 600) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            if at_head():
                return
        except OperationalError:
            pass
        if time.monotonic() > deadline:
            raise SystemExit("the database is not at the latest schema; is the migration job running?")
        time.sleep(3)


if __name__ == "__main__":
    {"upgrade": upgrade, "wait": wait}[sys.argv[1] if len(sys.argv) > 1 else "upgrade"]()
