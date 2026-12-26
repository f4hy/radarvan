"""Per-entity database repositories, each usable with just a Session."""

from .base import BaseRepo
from .bracket import BracketRepo
from .bracket_predictions import BracketPredictionRepo
from .commentary import (
    BracketSummaryRepo,
    GameNightSummaryRepo,
    MatchBlurbRepo,
    MatchupCommentaryRepo,
)
from .details import MatchDetailsRepo
from .maps import MapRepo
from .netstats import NetstatsRepo
from .matches import MatchDebugData, MatchRepo
from .profiles import ProfileRepo
from .push_subscriptions import PushSubscriptionRepo, PushTarget
from .replays import AllFilesForId, FileListing, ReplayRepo, ReplayToProcess
from .stats import StatsRepo
from .tournaments import TournamentRepo
from .users import UserRepo
from .votes import MapVoteRepo, VoteLimitExceeded

__all__ = [
    "AllFilesForId",
    "BaseRepo",
    "BracketPredictionRepo",
    "BracketRepo",
    "BracketSummaryRepo",
    "FileListing",
    "GameNightSummaryRepo",
    "MapRepo",
    "MapVoteRepo",
    "MatchBlurbRepo",
    "MatchDebugData",
    "MatchDetailsRepo",
    "MatchRepo",
    "MatchupCommentaryRepo",
    "NetstatsRepo",
    "ProfileRepo",
    "PushSubscriptionRepo",
    "PushTarget",
    "ReplayRepo",
    "ReplayToProcess",
    "StatsRepo",
    "TournamentRepo",
    "UserRepo",
    "VoteLimitExceeded",
]
