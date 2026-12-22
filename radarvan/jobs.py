"""Scheduled jobs, run by Heroku Scheduler on one-off dynos: ``python -m radarvan.jobs <job>``."""

import argparse
import asyncio
import os
import sys
import threading
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Final

import structlog
from opentelemetry import trace

from . import schedule
from .db_utils import DatabaseManager
from .dependencies import IS_DEV, db_manager
from .logging_config import configure_logging
from .notify import notify, notify_async
from .tracing import configure_tracing, flush_spans

logger = structlog.get_logger(__name__)
tracer = trace.get_tracer(__name__)

type Step = Callable[[DatabaseManager], Awaitable[None]]

# Steps within a job run in order, and a failed step doesn't stop the next.
# Nothing retries: Heroku Scheduler doesn't, and every job is safe to rerun by
# hand from the command in the failure notice. Scheduler times are UTC.
JOBS: dict[str, list[Step]] = {
    # 01:00, 07:00, 13:00, 19:00
    # Netstats right after, so a just-registered match gets its logs fetched;
    # details last, so no one's first view of a match pays for the S3 parse.
    "update_games": [
        schedule.update_games,
        schedule.sync_netstats,
        schedule.backfill_match_details,
    ],
    # Optional extra scheduler entry (e.g. hourly) to pick up late log uploads.
    "netstats": [schedule.sync_netstats],
    # 04:00. Profiles second: the superlatives pass leaves match_details_cache warm.
    "nightly_stats": [
        schedule.compute_and_save_superlatives,
        schedule.compute_and_save_player_profiles,
    ],
    # 11:00, the first slot after the 5am US Eastern game-night rollover in both
    # EST and EDT. Blurbs after the recap, so a recap failure can't take them down.
    "game_night": [
        schedule.compute_game_night_summary,
        schedule.compute_match_blurbs,
    ],
    # 17:00, noon US Eastern in EST and 1pm in EDT. Scheduler has no weekly
    # interval, so this runs daily and the step posts only on Wed and Sat.
    "map_vote_reminder": [schedule.remind_map_votes],
}


# A wedged job holds its dyno until Scheduler's next run of it replaces the
# dyno, a day later, with no notice and no spans. An await-level timeout can't
# interrupt a step blocked in a worker thread, so a timer thread ends the
# process instead.
JOB_TIME_LIMIT_S: Final = 60 * 60


def _rerun_hint(job: str) -> str:
    return f"Rerun: `heroku run -a radarvan -- python -m radarvan.jobs {job}`"


def _failed_message(job: str, step: str, exc: BaseException) -> str:
    detail = f"{type(exc).__name__}: {exc}"[:500]
    return f"Scheduled job `{job}` failed in `{step}`: {detail}\n{_rerun_hint(job)}"


def _kill_overdue(job: str) -> None:
    logger.error("job hit its time limit, exiting", job=job, limit_s=JOB_TIME_LIMIT_S)
    posted = notify(
        f"Scheduled job `{job}` killed after {JOB_TIME_LIMIT_S // 60} min.\n"
        f"{_rerun_hint(job)}"
    )
    if posted is not None:
        with suppress(TimeoutError):
            posted.result(timeout=30)
    flush_spans()
    os._exit(1)


async def run(job: str, manager: DatabaseManager) -> bool:
    ok = True
    with tracer.start_as_current_span(f"job {job}") as job_span:
        for step in JOBS[job]:
            logger.info("job step starting", job=job, step=step.__name__)
            try:
                with tracer.start_as_current_span(f"job step {step.__name__}"):
                    await step(manager)
            except Exception as exc:
                logger.exception("job step failed", job=job, step=step.__name__)
                await notify_async(_failed_message(job, step.__name__, exc))
                ok = False
        if not ok:
            job_span.set_status(trace.StatusCode.ERROR)
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m radarvan.jobs")
    parser.add_argument("job", choices=JOBS)
    job = parser.parse_args().job
    configure_logging(dev=IS_DEV)
    # The SDK provider flushes queued spans at interpreter exit, sys.exit included.
    configure_tracing()
    watchdog = threading.Timer(JOB_TIME_LIMIT_S, _kill_overdue, args=(job,))
    watchdog.daemon = True
    watchdog.start()
    if not asyncio.run(run(job, db_manager)):
        sys.exit(1)


if __name__ == "__main__":
    main()
