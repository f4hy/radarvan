"""Query layer: what a request is asking about, separate from how it is served.

`routes/` owns HTTP - status codes, response models, auth. The modules here own
*selection*: which games, which players, which window. Handlers were carrying both,
and the selection half is the part that has to agree between endpoints.

Imports go one way: `routes` -> `queries` -> `cache`/`repositories`. Nothing here
may import from `routes`.
"""

from .game_night import (
    NightGame,
    NightGames,
    build_night_recap,
    closed_nights_within,
    counted_on_night,
    latest_closed_night,
    night_narratives,
    uncounted_reason,
    on_night,
    with_blurbs,
)
from .netstats import lag_flags_on, night_netstats
from .powers import (
    PowerIndex,
    power_index,
    power_stats,
    profile_for,
)
from .games import (
    FORMAT_DESCRIPTION,
    MONTHS_BACK_DESCRIPTION,
    AllGames,
    CompetitiveGames,
    UnfilteredCompetitiveGames,
    WindowedAllGames,
    WindowedCompetitiveGames,
    all_games,
    competitive_games,
)

__all__ = [
    "FORMAT_DESCRIPTION",
    "MONTHS_BACK_DESCRIPTION",
    "AllGames",
    "CompetitiveGames",
    "NightGame",
    "NightGames",
    "PowerIndex",
    "UnfilteredCompetitiveGames",
    "WindowedAllGames",
    "WindowedCompetitiveGames",
    "all_games",
    "build_night_recap",
    "closed_nights_within",
    "competitive_games",
    "counted_on_night",
    "lag_flags_on",
    "latest_closed_night",
    "night_narratives",
    "night_netstats",
    "on_night",
    "power_index",
    "power_stats",
    "profile_for",
    "uncounted_reason",
    "with_blurbs",
]
