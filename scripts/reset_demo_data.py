"""Truncate all catalogue tables (test/dev data from manual smoke-testing) before
seeding the final, clean demo dataset for the deployed URL and the demo video.

Usage: python scripts/reset_demo_data.py --yes
"""
import argparse
import asyncio
import pathlib
import sys

import asyncpg
from dotenv import load_dotenv

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from catalogue.config import get_settings

load_dotenv()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="skip confirmation prompt")
    args = parser.parse_args()

    if not args.yes:
        print("Refusing to truncate without --yes")
        return

    settings = get_settings()
    conn = await asyncpg.connect(dsn=settings.database_url_direct or settings.database_url)
    try:
        await conn.execute(
            "TRUNCATE audit_log, reader_fact_history, backfill_queue, facts, topic_aliases, topics RESTART IDENTITY CASCADE"
        )
        print("Truncated all catalogue tables.")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
