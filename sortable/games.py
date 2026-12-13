"""Load, generate, store and check the daily games."""

from __future__ import annotations

import datetime
import fcntl
import hashlib
import json
import os
import random
import re
import secrets
import tempfile
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

ITEMS_PER_GAME = 6

SORT_DIRECTIONS = ("descending", "ascending")

# The id of a practice game: 12 lowercase hexadecimal characters.
PRACTICE_GAME_ID_PATTERN = re.compile(r"[0-9a-f]{12}")


class GameDefinitionError(ValueError):
    """A game definition is not valid."""


@dataclass(frozen=True)
class Game:
    """One day's game.

    The items are in the correct order: the first item goes at the top.
    """

    date: datetime.date
    title: str
    top_label: str
    bottom_label: str
    items: list[dict]
    source: str
    unit: str = ""
    sort_direction: str = "descending"
    # The date of the values (YYYY-MM-DD), or an empty string.
    as_of: str = ""
    # A note below the title that explains the question, or an empty string.
    note: str = ""
    # The Wikimedia username of the person who submitted the game, or an
    # empty string.
    submitted_by: str = ""

    def to_json(self) -> dict:
        return {
            "date": self.date.isoformat(),
            "title": self.title,
            "note": self.note,
            "submitted_by": self.submitted_by,
            "top_label": self.top_label,
            "bottom_label": self.bottom_label,
            "unit": self.unit,
            "order": self.sort_direction,
            "as_of": self.as_of,
            "source": self.source,
            "items": self.items,
        }

    @property
    def is_generated(self) -> bool:
        return self.source.startswith("generated:")

    @property
    def submitter_url(self) -> str:
        """Return the Meta-Wiki user page of the submitter, or an empty string."""
        if not self.submitted_by:
            return ""
        username = urllib.parse.quote(self.submitted_by.replace(" ", "_"))
        return f"https://meta.wikimedia.org/wiki/User:{username}"

    def fingerprint(self) -> str:
        """Return a short hash of the question and the items.

        The client keeps the progress of a player for each date and
        fingerprint. If the game for a date changes, the old progress is
        not used.
        """
        game_content = [self.title] + [[item["label"], item["value"]] for item in self.items]
        return hashlib.sha256(json.dumps(game_content).encode()).hexdigest()[:12]

    def start_order(self) -> list[int]:
        """Return the shuffled start order as a list of indexes into the items.

        The shuffle uses the date and the fingerprint as the seed, so all
        players get the same start order. No item starts in its correct
        position.
        """
        rng = random.Random(f"sortable-start-order-{self.date.isoformat()}-{self.fingerprint()}")
        item_indexes = list(range(len(self.items)))
        while True:
            rng.shuffle(item_indexes)
            if all(index != position for position, index in enumerate(item_indexes)):
                return item_indexes

    def public_items(self) -> list[dict]:
        """Return the items in the start order, without their values.

        The id of each item is its position in the start order. The ids do
        not tell the client anything about the correct order.
        """
        return [
            {
                "id": item_id,
                "label": self.items[index]["label"],
            }
            for item_id, index in enumerate(self.start_order())
        ]

    def check_guess(self, guessed_item_ids: list[int]) -> list[bool]:
        """Return, for each position, whether the guessed item is correct."""
        start_order = self.start_order()
        if sorted(guessed_item_ids) != list(range(len(start_order))):
            raise ValueError("The guess must contain each item id exactly once.")
        return [
            start_order[item_id] == position
            for position, item_id in enumerate(guessed_item_ids)
        ]

    def revealed_items(self) -> dict[int, dict]:
        """Return the full item data for each item id, to show after a win."""
        return {
            item_id: self.items[index]
            for item_id, index in enumerate(self.start_order())
        }


def format_value(value: int | float) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,}"
    return f"{int(value):,}"


def build_game(definition: dict, date: datetime.date, source: str) -> Game:
    """Validate a game definition and make a Game from it.

    The definition is the same for manual games and generated games. See
    games/README.md for the format.
    """
    for key in ("title", "top_label", "bottom_label", "items"):
        if not definition.get(key):
            raise GameDefinitionError(f"The game has no '{key}'.")
    sort_direction = definition.get("order", "descending")
    if sort_direction not in SORT_DIRECTIONS:
        raise GameDefinitionError(
            f"'order' must be one of {', '.join(SORT_DIRECTIONS)}, not '{sort_direction}'."
        )
    as_of = str(definition.get("as_of") or "")
    if as_of:
        try:
            datetime.date.fromisoformat(as_of)
        except ValueError as error:
            raise GameDefinitionError(f"'as_of' must be a date in YYYY-MM-DD format, not '{as_of}'.") from error
    raw_items = definition["items"]
    if len(raw_items) != ITEMS_PER_GAME:
        raise GameDefinitionError(
            f"The game must have exactly {ITEMS_PER_GAME} items, not {len(raw_items)}."
        )

    game_items = []
    for raw_item in raw_items:
        label = raw_item.get("label")
        value = raw_item.get("value")
        if not label:
            raise GameDefinitionError(f"An item has no 'label': {raw_item}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise GameDefinitionError(f"The item '{label}' has no numeric 'value'.")
        game_items.append(
            {
                "label": str(label),
                "value": value,
                "display": str(raw_item.get("display") or format_value(value)),
                "url": str(raw_item.get("url", "")),
            }
        )
    if len({item["value"] for item in game_items}) != len(game_items):
        raise GameDefinitionError("Two or more items have the same value.")
    if len({item["label"] for item in game_items}) != len(game_items):
        raise GameDefinitionError("Two or more items have the same label.")

    game_items.sort(key=lambda item: item["value"], reverse=sort_direction == "descending")
    return Game(
        date=date,
        title=str(definition["title"]),
        note=str(definition.get("note") or ""),
        submitted_by=str(definition.get("submitted_by") or "").strip(),
        top_label=str(definition["top_label"]),
        bottom_label=str(definition["bottom_label"]),
        unit=str(definition.get("unit", "")),
        items=game_items,
        source=source,
        sort_direction=sort_direction,
        as_of=as_of,
    )


class GameStore:
    """Find the game for a date.

    The store first looks for a manual game in the games directory. If there
    is none, it uses the game that it generated before for that date, or it
    generates a new one and saves it. All players thus get the same game,
    with the same numbers, for the full day.
    """

    def __init__(self, manual_games_dir: Path, cache_dir: Path, generate_game):
        self.manual_games_dir = Path(manual_games_dir)
        self.cache_dir = Path(cache_dir)
        self.generate_game = generate_game

    def manual_game_path(self, date: datetime.date) -> Path:
        return self.manual_games_dir / f"{date.isoformat()}.json"

    def cached_game_path(self, date: datetime.date) -> Path:
        return self.cache_dir / f"{date.isoformat()}.json"

    def load_manual_game(self, date: datetime.date) -> Game | None:
        path = self.manual_game_path(date)
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as game_file:
            definition = json.load(game_file)
        return build_game(definition, date, source="manual")

    def load_cached_game(self, date: datetime.date) -> Game | None:
        path = self.cached_game_path(date)
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as game_file:
            stored_game = json.load(game_file)
        return build_game(stored_game, date, source=stored_game["source"])

    def save_cached_game(self, game: Game, replace: bool = False) -> Game:
        """Save a generated game, unless a different process saved one first.

        If replace is true, replace the saved game for the date.
        Return the game that is in the cache after the save.
        """
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cached_game_path(game.date)
        file_descriptor, temp_path = tempfile.mkstemp(dir=self.cache_dir, suffix=".tmp")
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as temp_file:
                json.dump(game.to_json(), temp_file, indent="\t", ensure_ascii=False)
            if replace:
                os.replace(temp_path, path)
                return game
            # A hard link fails if the file exists. Thus the first saved game wins.
            os.link(temp_path, path)
        except FileExistsError:
            return self.load_cached_game(game.date)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
        return game

    def previous_generator_name(self, date: datetime.date) -> str | None:
        """Return the generator name of the saved game for the day before a date.

        Return None if there is no generated game for that day.
        """
        previous_game = self.load_cached_game(date - datetime.timedelta(days=1))
        if previous_game is None or not previous_game.source.startswith("generated:"):
            return None
        return previous_game.source.removeprefix("generated:")

    def get_game(self, date: datetime.date) -> Game:
        manual_game = self.load_manual_game(date)
        if manual_game:
            return manual_game
        cached_game = self.load_cached_game(date)
        if cached_game:
            return cached_game
        # Only one process generates a game at a time. The other processes
        # wait and then use the saved game. This keeps the API requests serial.
        # The new game does not use the category of the game for the day
        # before, so players do not get the same category two days in a row.
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with (self.cache_dir / "generate.lock").open("w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                return self.load_cached_game(date) or self.save_cached_game(
                    self.generate_game(
                        date, excluded_generator_name=self.previous_generator_name(date)
                    )
                )
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)

    def practice_game_path(self, practice_game_id: str) -> Path:
        if not PRACTICE_GAME_ID_PATTERN.fullmatch(practice_game_id):
            raise ValueError(f"'{practice_game_id}' is not a practice game id.")
        return self.cache_dir / "practice" / f"{practice_game_id}.json"

    def save_practice_game(self, game: Game) -> str:
        """Save a game to prototype locally, and return its id.

        Practice games are separate from the daily games.
        """
        practice_game_id = secrets.token_hex(6)
        path = self.practice_game_path(practice_game_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as game_file:
            json.dump(game.to_json(), game_file, indent="\t", ensure_ascii=False)
        return practice_game_id

    def load_practice_game(self, practice_game_id: str) -> Game | None:
        path = self.practice_game_path(practice_game_id)
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as game_file:
            stored_game = json.load(game_file)
        return build_game(
            stored_game,
            datetime.date.fromisoformat(stored_game["date"]),
            source=stored_game["source"],
        )

    def manual_game_dates(self) -> set[datetime.date]:
        """Return the dates that have a manual game file.

        The method does not validate the files. It ignores files that do
        not have a date as their name.
        """
        manual_game_dates = set()
        for path in self.manual_games_dir.glob("*.json"):
            try:
                manual_game_dates.add(datetime.date.fromisoformat(path.stem))
            except ValueError:
                continue
        return manual_game_dates

    def find_existing_game(self, date: datetime.date) -> Game | None:
        """Return the game for a date only if it exists. Do not generate it."""
        return self.load_manual_game(date) or self.load_cached_game(date)

