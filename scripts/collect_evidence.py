"""Regenerate evidence/*.log from real commands; the DSN is read from the environment.

Usage:

    PG16_URL=<dsn> python scripts/collect_evidence.py

Every log starts with the command that produced it and the masked DSN, and every
secret (host, port, database, password) is replaced by ``***`` before writing, so
the logs can be committed.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
from importlib import metadata as importlib_metadata
import sys
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import text  # noqa: E402

from crm.db import MASKED_DSN, database_url, make_engine  # noqa: E402

EVIDENCE = REPO_ROOT / "evidence"
SCHEMA = os.environ.get("PG16_VERIFY_SCHEMA", "ch2771_verify").strip() or "ch2771_verify"
PYTHON = sys.executable


def secrets() -> list[str]:
    """Values that must never reach a committed log, longest first."""
    dsn = os.environ.get("PG16_URL", "").strip()
    values: list[str] = []
    if dsn:
        parsed = urlparse(dsn)
        values += [
            dsn,
            unquote(parsed.password or ""),
            parsed.hostname or "",
            str(parsed.port or ""),
            parsed.path.lstrip("/"),
        ]
    values += ["127.0.0.1", "localhost", "0.0.0.0"]
    unique = {value for value in values if value and len(value) > 2}
    return sorted(unique, key=len, reverse=True)


# Local machine paths must never reach a committed log.
WINDOWS_PATH = re.compile(r'[A-Za-z]:\\[^\s"<>|]+')


def scrub(value: str) -> str:
    """Replace every secret and every local absolute path with a placeholder."""
    for secret in secrets():
        value = value.replace(secret, "***")
    return WINDOWS_PATH.sub("<path>", value)


def run(
    argv: list[str],
    extra_env: dict[str, str] | None = None,
    unset_env: tuple[str, ...] = (),
) -> tuple[int, str]:
    """Run one command in the repository root and return (exit code, scrubbed output)."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if extra_env:
        env.update(extra_env)
    for name in unset_env:
        env.pop(name, None)
    completed = subprocess.run(
        argv,
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    return completed.returncode, scrub(completed.stdout)


def write_log(
    name: str,
    commands: list[str],
    body: str,
    notes: list[str] | None = None,
) -> None:
    """Write one evidence log with a reproducible header."""
    EVIDENCE.mkdir(exist_ok=True)
    header = [
        "evidence/" + name,
        "DSN: " + MASKED_DSN,
        "python: Python " + platform.python_version() + " (" + Path(sys.executable).name + ")",
        "schema: " + SCHEMA,
    ]
    if notes:
        header += notes
    header += ["commands:"]
    header += ["  " + command for command in commands]
    content = "\n".join(header) + "\n\n" + body.rstrip() + "\n"
    (EVIDENCE / name).write_text(content, encoding="utf-8")


def environment_body() -> str:
    """Describe the interpreter, the packages and the server."""
    engine = make_engine(database_url())
    try:
        with engine.connect() as conn:
            server = conn.execute(text("SELECT version()")).scalar_one()
            vector = conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar()
    finally:
        engine.dispose()
    wanted = ("SQLAlchemy", "alembic", "psycopg", "pytest")
    pinned = []
    for name in wanted:
        try:
            pinned.append(name + "==" + importlib_metadata.version(name))
        except importlib_metadata.PackageNotFoundError:
            pinned.append(name + "=not installed")
    lines = [
        "interpreter : Python " + platform.python_version(),
        "platform    : " + platform.platform(),
        "packages    : " + ", ".join(pinned),
        "server      : " + server,
        "pgvector    : " + (vector or "not installed"),
    ]
    return "\n".join(lines)


def main() -> int:
    """Collect every log; return 0 only when every command succeeded."""
    database_url()
    engine = make_engine(database_url())
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
    engine.dispose()

    failures: list[str] = []

    write_log(
        "01-environment.log",
        ["importlib.metadata.version() for SQLAlchemy/alembic/psycopg/pytest", "SELECT version(), pg_extension"],
        environment_body(),
    )

    code, output = run([PYTHON, "-m", "alembic", "upgrade", "head"], {"PG16_SCHEMA": SCHEMA})
    write_log(
        "02-alembic-upgrade.log",
        ["alembic upgrade head"],
        output,
    )
    if code != 0:
        failures.append("02-alembic-upgrade exit " + str(code))

    code, output = run([PYTHON, "-m", "alembic", "current"], {"PG16_SCHEMA": SCHEMA})
    upgrade_current = output
    code, output = run([PYTHON, "-m", "alembic", "check"], {"PG16_SCHEMA": SCHEMA})
    write_log(
        "03-alembic-check.log",
        ["alembic current", "alembic check"],
        upgrade_current + "\n" + output,
    )
    if code != 0:
        failures.append("03-alembic-check exit " + str(code))

    code_down, down_output = run([PYTHON, "-m", "alembic", "downgrade", "base"], {"PG16_SCHEMA": SCHEMA})
    code_current, current_output = run([PYTHON, "-m", "alembic", "current"], {"PG16_SCHEMA": SCHEMA})
    code_up, up_output = run([PYTHON, "-m", "alembic", "upgrade", "head"], {"PG16_SCHEMA": SCHEMA})
    code_final, final_output = run([PYTHON, "-m", "alembic", "current"], {"PG16_SCHEMA": SCHEMA})
    write_log(
        "04-alembic-downgrade-upgrade.log",
        [
            "alembic downgrade base",
            "alembic current",
            "alembic upgrade head",
            "alembic current",
        ],
        down_output + "\n" + current_output + "\n" + up_output + "\n" + final_output,
    )
    for label, status in (
        ("downgrade base", code_down),
        ("current after downgrade", code_current),
        ("upgrade head", code_up),
        ("current after upgrade", code_final),
    ):
        if status != 0:
            failures.append("04-" + label + " exit " + str(status))

    code, output = run([PYTHON, "scripts/inspect_schema.py"], {"PG16_SCHEMA": SCHEMA + "_inspect"})
    write_log(
        "05-schema-inspect.log",
        ["python scripts/inspect_schema.py"],
        output,
    )
    if code != 0:
        failures.append("05-schema-inspect exit " + str(code))

    code, output = run([PYTHON, "scripts/explain_demo.py"], {"PG16_SCHEMA": SCHEMA + "_explain"})
    write_log(
        "06-explain.log",
        ["python scripts/explain_demo.py"],
        output,
    )
    if code != 0:
        failures.append("06-explain exit " + str(code))

    code, output = run([PYTHON, "-m", "pytest", "-v"])
    write_log(
        "07-pytest.log",
        ["python -m pytest -v"],
        output,
    )
    if code != 0:
        failures.append("07-pytest exit " + str(code))

    # Offline contract tests: remove PG16_URL from the child environment so the
    # live suite must skip while the metadata / migration-SQL / pin unit tests run.
    code, output = run(
        [PYTHON, "-m", "pytest", "-q", "-p", "no:randomly"],
        unset_env=("PG16_URL",),
    )
    write_log(
        "08-offline-tests.log",
        ["PG16_URL unset; python -m pytest -q -p no:randomly"],
        output,
        notes=["mode: offline contract tests (no PG16_URL, no database connection)"],
    )
    if code != 0:
        failures.append("08-offline exit " + str(code))

    engine = make_engine(database_url())
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
    engine.dispose()

    print("evidence written to " + str(EVIDENCE))
    if failures:
        print("FAILURES:")
        for failure in failures:
            print("  " + failure)
        return 1
    print("all evidence commands exited 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
