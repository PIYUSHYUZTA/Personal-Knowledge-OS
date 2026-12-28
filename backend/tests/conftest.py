"""
Settings for the tests. They get a database of their own, so your notes stay untouched.
"""

import os
import shutil
import tempfile
from pathlib import Path

folder = Path(tempfile.mkdtemp(prefix="pkos-tests-"))
os.environ.update(
    DATABASE_URL=f"sqlite:///{(folder / 'test.db').as_posix()}",
    SECRET_KEY="a-key-that-only-the-tests-use-0123456789",
    AUTH_RATE_LIMIT_MAX_ATTEMPTS="1000",
    COMPRESSION_ENABLED="false",
)

# The app reads the settings as soon as it is imported. The models describe the tables.
import app.models  # noqa: E402, F401
from app.database.connection import engine, init_db  # noqa: E402

init_db()


def pytest_sessionfinish():
    engine.dispose()
    shutil.rmtree(folder, ignore_errors=True)
