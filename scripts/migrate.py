"""Apply catalogue/schema.sql against DATABASE_URL_DIRECT.

Run with: python scripts/migrate.py
Uses the direct (non-pooled) connection because CREATE EXTENSION / DDL statements
are not reliably safe over a pgbouncer-style pooled connection.
"""
import pathlib
import sys

import psycopg
from dotenv import load_dotenv
import os

load_dotenv()

SCHEMA_PATH = pathlib.Path(__file__).resolve().parent.parent / "catalogue" / "schema.sql"


def main() -> None:
    dsn = os.environ.get("DATABASE_URL_DIRECT")
    if not dsn:
        print("DATABASE_URL_DIRECT not set in .env", file=sys.stderr)
        sys.exit(1)

    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
    print(f"Applied {SCHEMA_PATH} successfully.")


if __name__ == "__main__":
    main()
