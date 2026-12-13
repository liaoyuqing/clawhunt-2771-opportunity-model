"""Create or drop one throw-away schema; the suite never touches public."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from crm.db import database_url, make_engine  # noqa: E402


def main(argv: list[str]) -> int:
    """Apply ``create`` or ``drop`` to every schema named after the action."""
    if len(argv) < 3 or argv[1] not in {"create", "drop"}:
        print("usage: python scripts/schema_admin.py create|drop <schema> [<schema> ...]")
        return 2
    action = argv[1]
    engine = make_engine(database_url())
    try:
        with engine.begin() as conn:
            for schema in argv[2:]:
                if action == "create":
                    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
                else:
                    conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                print(f"{action} {schema}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
