"""``python -m seed``: fill the local database with demo screenings and candidates.

Runs about sixty applicants through the real screening use cases and database, with scripted
stand-ins for the LLM calls (no API key, no cost), then has recruiters work the queue. The
database must exist and be migrated first (``pnpm db:migrate``).

    pnpm seed
    pnpm seed --database-url sqlite:///./demo.sqlite
"""

import argparse
import asyncio
import logging

from sazon.platform.settings import Settings
from seed.run import AlreadySeeded, seed


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m seed", description=__doc__.splitlines()[0])
    p.add_argument("--database-url", help="default: the app's setting (SAZON_DATABASE_URL)")
    args = p.parse_args()
    logging.basicConfig(level=logging.WARNING)
    settings = Settings(database_url=args.database_url) if args.database_url else Settings()
    try:
        report = asyncio.run(seed(settings))
    except AlreadySeeded:
        print("This database already has the demo data; nothing added.")
        return
    print(
        f"Added {report.started} screenings, {len(report.candidates)} qualified candidates and "
        f"{report.decisions} recruiter decisions to {settings.database_url}."
    )


if __name__ == "__main__":
    main()
