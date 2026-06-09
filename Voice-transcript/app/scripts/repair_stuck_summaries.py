"""One-time script to repair CallAnalysis rows stuck in non-terminal summary states.

Usage::

    cd Voice-transcript
    python -m app.scripts.repair_stuck_summaries          # default: ≤7-day window
    python -m app.scripts.repair_stuck_summaries --days 14

The script runs ``repair_stuck_summaries`` from ``app.worker`` directly in the
current process (no arq worker required). It connects to Redis for re-enqueuing
summarize jobs, but degrades gracefully when Redis is unavailable (those rows
are force-failed instead of re-enqueued).
"""

import argparse
import asyncio
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


async def _main(max_age_days: int) -> None:
    from app.integrations.redis_client import init_redis_clients, close_redis_clients, arq_pool

    logger.info("Initialising Redis connections…")
    await init_redis_clients()

    ctx = {"redis": arq_pool}
    try:
        from app.worker import repair_stuck_summaries
        logger.info("Running repair_stuck_summaries(max_age_days=%d)…", max_age_days)
        await repair_stuck_summaries(ctx, max_age_days=max_age_days)
        logger.info("Done.")
    finally:
        await close_redis_clients()


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair stuck AI summary rows.")
    parser.add_argument(
        "--days", type=int, default=7,
        help="Maximum age of stuck rows to repair (default: 7 days).",
    )
    args = parser.parse_args()

    try:
        asyncio.run(_main(args.days))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
