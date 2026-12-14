"""Keep anonymous totals of the guess counts of solved games.

The store keeps only one total for each guess count group, for each date
and game. It keeps no data about the players: no IP addresses, no times
and no ids.
"""

from __future__ import annotations

import datetime
import fcntl
import json
import os
import tempfile
from pathlib import Path

# The guess count groups. The last group has all solves with 5 or more guesses.
GUESS_COUNT_GROUPS = ("1", "2", "3", "4", "5+")

# A guess count above this limit is not real. The store ignores it.
MAX_GUESS_COUNT = 25


def guess_count_group(guess_count: int) -> str:
    return str(guess_count) if guess_count < 5 else "5+"


def empty_totals() -> dict[str, int]:
    return {group: 0 for group in GUESS_COUNT_GROUPS}


class PlayStatsStore:
    """Save the totals in one JSON file for each date.

    The file has the totals for each game id (fingerprint), because the game
    for a date can change during the day:

        {"a1b2c3d4e5f6": {"1": 4, "2": 17, "3": 31, "4": 12, "5+": 6}}
    """

    def __init__(self, stats_dir: Path):
        self.stats_dir = Path(stats_dir)

    def stats_path(self, date: datetime.date) -> Path:
        return self.stats_dir / f"{date.isoformat()}.json"

    def load_all_totals(self, date: datetime.date) -> dict[str, dict[str, int]]:
        path = self.stats_path(date)
        if not path.exists():
            return {}
        with path.open(encoding="utf-8") as stats_file:
            return json.load(stats_file)

    def load_totals(self, date: datetime.date, game_id: str) -> dict[str, int]:
        """Return the total for each guess count group of one game."""
        return {**empty_totals(), **self.load_all_totals(date).get(game_id, {})}

    def record_solve(self, date: datetime.date, game_id: str, guess_count: int) -> bool:
        """Add one solve to the totals. Return False if the guess count is not valid."""
        if isinstance(guess_count, bool) or not isinstance(guess_count, int):
            return False
        if not 1 <= guess_count <= MAX_GUESS_COUNT:
            return False
        self.stats_dir.mkdir(parents=True, exist_ok=True)
        # The web service has more than one worker process. The lock makes
        # sure that two processes do not change the same file at the same time.
        with (self.stats_dir / "record.lock").open("w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                all_totals = self.load_all_totals(date)
                game_totals = {**empty_totals(), **all_totals.get(game_id, {})}
                game_totals[guess_count_group(guess_count)] += 1
                all_totals[game_id] = game_totals
                self.write_atomically(self.stats_path(date), all_totals)
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
        return True

    def write_atomically(self, path: Path, all_totals: dict) -> None:
        """Write to a temporary file first, so that a reader never sees half a file."""
        file_descriptor, temp_path = tempfile.mkstemp(dir=self.stats_dir, suffix=".tmp")
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as temp_file:
                json.dump(all_totals, temp_file, indent="\t")
            os.replace(temp_path, path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
