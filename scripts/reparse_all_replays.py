"""Reparse every match through cncstats, after a change there."""
# Usage: uv run python -m scripts.reparse_all_replays [--max-concurrent N] [--limit N]
# One replay per match_id: overlapping reparses of one match leave duplicate players.
# Bypasses the API server, so POST /api/clear_details_cache/ afterwards.

import argparse
import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor

from tqdm import tqdm

from radarvan import matches
from radarvan.db import ParsedReplayJson
from radarvan.db_utils import DatabaseManager
from radarvan.logging_config import configure_logging
from radarvan.repositories.replays import canonical_replay_sort_key

MAX_CONCURRENT = 30


def _pick_canonical(rows: list[ParsedReplayJson]) -> list[ParsedReplayJson]:
    """One row per match_id, the same one `get_replay_json_by_match_id` prefers."""
    best: dict[int, ParsedReplayJson] = {}
    best_key: dict[int, tuple[bool, int]] = {}
    for row in rows:
        key = canonical_replay_sort_key(row)
        if row.match_id not in best_key or key > best_key[row.match_id]:
            best[row.match_id] = row
            best_key[row.match_id] = key
    return list(best.values())


async def reparse_all(
    db_manager: DatabaseManager, max_concurrent: int, limit: int | None
) -> None:
    with db_manager.get_replay_manager() as replay_manager:
        candidates = _pick_canonical(replay_manager.list_jsons())
        if limit is not None:
            candidates = candidates[:limit]
        # Extract plain values while the session is open; attribute access fails later.
        work_items = [matches.ReparseInputs.from_row(row) for row in candidates]
    tqdm.write(f"Reparsing {len(work_items)} matches (max_concurrent={max_concurrent})")

    failed_match_ids: list[int] = []

    def work(item: matches.ReparseInputs) -> None:
        with db_manager.get_replay_manager() as rm:
            try:
                updated = matches.reparse_existing(item, rm)
                if updated:
                    rm.compute_and_save_composition(updated.id)
            except Exception:
                failed_match_ids.append(item.match_id)

    # Our own executor: the default one's size would cap concurrency below
    # `max_concurrent`.
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=max_concurrent) as executor:
        semaphore = asyncio.Semaphore(max_concurrent)

        async def reparse_one(item: matches.ReparseInputs) -> None:
            async with semaphore:
                await loop.run_in_executor(executor, work, item)

        tasks = [asyncio.ensure_future(reparse_one(item)) for item in work_items]
        for task in tqdm(
            asyncio.as_completed(tasks),
            total=len(tasks),
            desc="Reparsing replays",
            unit="replay",
            smoothing=0.1,
        ):
            await task

    tqdm.write(f"Reparse complete: {len(work_items)} total, {len(failed_match_ids)} failed")
    if failed_match_ids:
        tqdm.write(f"Failed match_ids: {failed_match_ids}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-concurrent",
        type=int,
        default=MAX_CONCURRENT,
        help=f"Max concurrent cncstats reparses (default/cap {MAX_CONCURRENT})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only reparse the first N replays (for testing a subset first)",
    )
    args = parser.parse_args()
    if args.max_concurrent > MAX_CONCURRENT:
        raise SystemExit(
            f"--max-concurrent must be <= {MAX_CONCURRENT} to avoid overwhelming cncstats"
        )

    constring = os.getenv("DATABASE_URL")
    if constring is None:
        raise RuntimeError("DATABASE_URL environment variable is not set")

    configure_logging(dev=True)
    # Silence all logging so only tqdm's progress bar shows. Failures are summarized at
    # the end.
    logging.disable(logging.CRITICAL)
    db_manager = DatabaseManager(constring)
    asyncio.run(reparse_all(db_manager, args.max_concurrent, args.limit))


if __name__ == "__main__":
    main()
