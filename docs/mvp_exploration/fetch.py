"""Fetch and cache what the MVP backtest needs from the local API (free endpoints only)."""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError

API = "http://localhost:8000"
CACHE = Path(__file__).parent / "cache"
CACHE.mkdir(exist_ok=True)


def get(path: str, key: str):
    f = CACHE / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text())
    for attempt in range(5):
        try:
            with urlopen(API + path, timeout=300) as r:
                data = json.loads(r.read())
            break
        except HTTPError as e:
            data = {"error": e.code}
            break
        except OSError:
            time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(f"giving up on {path}")
    f.write_text(json.dumps(data))
    return data


def is_candidate(m) -> bool:
    c = m.get("composition") or {}
    return (
        c.get("numTeams") == 2
        and not c.get("isCompStomp")
        and not m.get("has_ai")
        and not m.get("is_dev")
        and m.get("winning_team", 0) > 0
        and c.get("numHumans", 0) >= 2
        and c.get("isBalanced")
    )


def main(n_nights: int) -> None:
    dates = get("/api/dates/", "dates")
    nights = list(dates)[:n_nights]
    with ThreadPoolExecutor(4) as ex:
        per_night = list(
            ex.map(lambda d: get(f"/api/matches/by_date/{d}", f"night_{d}"), nights)
        )
    ids = [m["id"] for night in per_night for m in night["matches"] if is_candidate(m)]
    print(f"{len(nights)} nights, {len(ids)} candidate matches", flush=True)
    with ThreadPoolExecutor(6) as ex:
        for i, _ in enumerate(
            ex.map(lambda i: (get(f"/api/details/{i}", f"details_{i}"),
                              get(f"/api/predict/match/{i}", f"predict_{i}")), ids)
        ):
            if i % 50 == 0:
                print(i, flush=True)
    get("/api/player_ratings/", "ratings")
    # Per-night rating changes, so analyze.py can rebuild each night's pre-night rating.
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda d: get(f"/api/player_ratings/daily_changes/?for_date={d}", f"rchg_{d}"), nights))


if __name__ == "__main__":
    main(int(sys.argv[1]))
