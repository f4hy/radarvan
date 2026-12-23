"""What kind of slot a player occupies: human, CPU, or observer."""
# A leaf module, so every layer can share it. The replay header is the authority.

from enum import IntEnum

from .cncstats_model.header import Player as HeaderPlayer
from .player_ids import is_cpu_name

# SAGE marks a spectator slot with playerTemplate -2 (the summary side is
# "Observer", and utils.cncstats_faction_to_general maps -2 to UNRECOGNIZED).
OBSERVER_PLAYER_TEMPLATE = "-2"


class PlayerRole(IntEnum):
    """The kind of slot a player occupied."""

    # HUMAN and CPU both compete. OBSERVER includes empty and disconnected slots.

    HUMAN = 0
    CPU = 1
    OBSERVER = 2


def role_from_header(player_header: HeaderPlayer) -> PlayerRole:
    """Classify a raw replay-header slot."""
    # Test for observers first: they too have type "H", and differ only in
    # playerTemplate.
    if player_header.type not in ("H", "C"):
        return PlayerRole.OBSERVER
    if player_header.player_template.strip() == OBSERVER_PLAYER_TEMPLATE:
        return PlayerRole.OBSERVER
    if player_header.type == "C":
        return PlayerRole.CPU
    return PlayerRole.HUMAN


def normalize_color(raw: str | None) -> str:
    """SAGE colour string ("ColorMetallicGrey") -> colour key ("metallicgrey")."""
    # `resolve_player_name` tells the shared "pc" alias apart by this key.
    return (raw or "").lower().replace("color", "")


def start_position_from_header(player_header: HeaderPlayer) -> int | None:
    """Header start position is 0-based; everything downstream is 1-based."""
    try:
        return int(player_header.starting_position or "") + 1
    # Keep the parens: ml/ imports this under Python 3.13, where the bare form is a
    # SyntaxError.
    except (ValueError, TypeError):  # fmt: skip
        return None


def team_from_header(player_header: HeaderPlayer) -> int:
    """The slot's team, 1-based: -1 for a spectator, 0 for teamless."""
    # Here, not in utils, to avoid an import cycle.
    if role_from_header(player_header) == PlayerRole.OBSERVER:
        return -1
    team_num = int(player_header.team or "-1")
    return 0 if team_num < 0 else team_num + 1


def resolve_role(
    role: int | None, name: str, color: str = "", is_observer: bool = False
) -> PlayerRole:
    """The recorded role if there is one, else a name-based guess."""
    if role is not None:
        return PlayerRole(role)
    return role_from_name(name, color, is_observer=is_observer)


def role_from_name(name: str, color: str = "", is_observer: bool = False) -> PlayerRole:
    """Best-effort role from a name; it only recognizes known CPU names."""
    # Never use it when a stored role is available.
    if is_observer:
        return PlayerRole.OBSERVER
    if is_cpu_name(name, color):
        return PlayerRole.CPU
    return PlayerRole.HUMAN
