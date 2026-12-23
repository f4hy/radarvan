"""Known players and their aliases, name resolution, and admin checks."""

import os

PLAYERS = {
    "wild": "A1AF434A9790",
    "modus": "09BAC013F91C",
    "Mod": "4046F3C8B32E",  # new laptop
    "bill": "5211058E5C33",
    "neo": "872FB64BC80D",
    "Skip": "7E00462DFB0F",
    "Tytan": "BE3C6996A715",
    "Pancake": "0F581CE73940",
    "Syn": "AABC3F9C1BD7",
    "Gorn": "E590BC7EC80D",
    "CoreDog": "528B373177B5",
    "Fer": "C6D491FD7F19",
}


PLAYER_NAME_MAPPING = {
    "skip": "Skip",
    "skp": "Skip",
    "sk": "Skip",
    "skippy": "Skip",
    "skippy1999": "Skip",
    "mod": "Modus",
    "modus": "Modus",
    "131": "OneThree111",
    "onethree111": "OneThree111",
    "onethree111_2": "OneThree111",
    "neo": "Neo",
    "pan": "Pancake",
    "cake": "Pancake",
    "pc": "Pancake",
    "pancake": "Pancake",
    "w": "WildCard",
    "wld": "WildCard",
    "wild": "WildCard",
    "wildcard": "WildCard",
    "ktkelly16": "WildCard",
    "cd": "CoreDawg",
    "coredawg": "CoreDawg",
    "c": "CoreDawg",
    "cor": "CoreDawg",
    "cb": "CoreDawg",
    "cd@wg": "CoreDawg",
    "cdawg": "CoreDawg",
    "cdog": "CoreDawg",
    "cdg": "CoreDawg",
    "cdwg": "CoreDawg",
    "syn": "Syn",
    "stm": "STM",
    "ty": "Tytan",
    "tytan": "Tytan",
    "tyt": "Tytan",
    "t": "Tytan",
    "grn": "Gorn",
    "gorn": "Gorn",
    "go": "Gorn",
    "scottagorn": "Gorn",
    "fer": "EnragedFerret",
    "ferret": "EnragedFerret",
    "enragedferret": "EnragedFerret",
    "pcaps": "pcap",
    "pcap": "pcap",
    "g.c": "pcap",
    "gc": "pcap",
    "shft": "Shifty",
    "shift": "Shifty",
    "shifty": "Shifty",
    "wilywolf": "WilyWolf",
    "excal": "Excal",
    "excal^": "Excal",
    "exc": "Excal",
    "[ooe]excal^": "Excal",
    "[ooe]excal": "Excal",
    "domi": "Domi",
    "dominator": "Domi",
    "-dominator-": "Domi",
    "marakar": "Marakar",
    "marakar*": "Marakar",
    "maraka": "Marakar",
    "maraka*": "Marakar",
    "mar": "Marakar",
    "mrk": "Marakar",
    "[ooe]marakar": "Marakar",
    "[ooe]marakar*": "Marakar",
    "[ooe]maraka": "Marakar",
    "[ooe]maraka*": "Marakar",
}

CPU_NAME_MAPPING = {
    "cpu": "HardArmy",
    "hardarmy": "HardArmy",
    "hard army": "HardArmy",
    "mediumarmy": "MediumArmy",
    "medium army": "MediumArmy",
    "easyarmy": "EasyArmy",
    "easy army": "EasyArmy",
    "tacticalai": "TacticalAI",
    "tactical ai": "TacticalAI",
}

NAME_MAPPING = PLAYER_NAME_MAPPING | CPU_NAME_MAPPING

PLAYER_NAMES = set(NAME_MAPPING.values())

# Built once at import: `is_cpu_name` runs per player per match over the whole corpus.
CPU_NAMES: frozenset[str] = frozenset(CPU_NAME_MAPPING.values())
HUMAN_NAMES: frozenset[str] = frozenset(PLAYER_NAME_MAPPING.values())


def _discord_ids(name: str) -> frozenset[str]:
    return frozenset(
        value.strip() for value in os.getenv(name, "").split(",") if value.strip()
    )


# Privileges attach to Discord's stable account ID, never to the player name a
# user can select in the UI. IDs live in deployment configuration rather than
# this public repository.
ADMIN_DISCORD_IDS = _discord_ids("ADMIN_DISCORD_IDS")
TOURNAMENT_ADMIN_DISCORD_IDS = _discord_ids("TOURNAMENT_ADMIN_DISCORD_IDS")
OPS_ADMIN_DISCORD_IDS = _discord_ids("OPS_ADMIN_DISCORD_IDS")


def is_admin(discord_id: str | None) -> bool:
    return discord_id is not None and discord_id in ADMIN_DISCORD_IDS


# gentool.net directories to skip even though they contain a known player's ID, because
# another client shares it. Matched on the full directory name.
BLOCKED_SCRAPE_DIRS: set[str] = {"akram_7E00462DFB0F", "DESKTOP-CQM9_7E00462DFB0F"}


def is_tournament_admin(discord_id: str | None) -> bool:
    return discord_id is not None and discord_id in TOURNAMENT_ADMIN_DISCORD_IDS


def is_ops_admin(discord_id: str | None) -> bool:
    return discord_id is not None and discord_id in OPS_ADMIN_DISCORD_IDS


def resolve_player_name(name: str, color: str = "") -> str:
    """Resolve a player name from their in-game name and optional color."""
    if name.lower() == "pc":
        if color.lower() == "purple":
            return "pcap"
        if color.lower() == "pink" or color == "":
            return "Pancake"
        return "pcap"
    return NAME_MAPPING.get(name.lower(), name)


def is_cpu_name(name: str, color: str = "") -> bool:
    """True if the resolved name is a known CPU/AI opponent (any CPU_NAME_MAPPING side)."""
    return resolve_player_name(name, color) in CPU_NAMES
