"""Generate a game automatically when there is no manual game for a date.

Each generator is a function that takes a random number generator and a
GeneratorContext, and returns a game definition in the same format as a
manual game file (see games/README.md). To add a category, write a generator
and add it to GAME_GENERATORS.
"""

from __future__ import annotations

import datetime
import random
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from . import creation_dates, site_statistics
from .games import ITEMS_PER_GAME, Game, build_game

# If the chosen wikis have the same value, choose again. Stop after this
# number of attempts.
MAX_SAMPLE_ATTEMPTS = 5

# Choose the Wikipedias for the creation date game only from this number of
# the largest Wikipedias, by number of articles.
WIKIPEDIA_CREATION_DATE_MAX_RANK = 100


# The names of the projects, by site matrix code.
PROJECT_NAMES = {
    "wiki": "Wikipedia",
    "wiktionary": "Wiktionary",
    "wikibooks": "Wikibooks",
    "wikiquote": "Wikiquote",
    "wikisource": "Wikisource",
    "wikiversity": "Wikiversity",
    "wikivoyage": "Wikivoyage",
}


@dataclass(frozen=True)
class GeneratorContext:
    user_agent: str
    # The directory of the statistics snapshot.
    cache_dir: Path


@dataclass(frozen=True)
class WikipediaStatisticCategory:
    """A game that sorts Wikipedias by one siteinfo statistic."""

    # The key in the siteinfo statistics, for example "articles". See
    # https://www.mediawiki.org/wiki/API:Siteinfo#statistics
    statistic: str
    title: str
    top_label: str
    bottom_label: str
    unit: str
    # Choose only from this number of the largest Wikipedias, by the
    # statistic. Most Wikipedias are small, and players do not know them.
    max_rank: int = 100


def sample_across_range(rng: random.Random, ranked_entries: list[dict]) -> list[dict]:
    """Choose one entry from each of ITEMS_PER_GAME equal groups.

    The entries must be sorted by value. The groups split the ranking into
    equal parts, so the chosen entries come from the full range of values:
    one from the largest, one from the smallest, and others in between.
    """
    if len(ranked_entries) < ITEMS_PER_GAME:
        raise ValueError("There are not enough entries to choose from.")
    group_bounds = [
        len(ranked_entries) * group_index // ITEMS_PER_GAME
        for group_index in range(ITEMS_PER_GAME + 1)
    ]
    return [
        rng.choice(ranked_entries[group_start:group_end])
        for group_start, group_end in zip(group_bounds, group_bounds[1:])
    ]


def generate_wikipedias_by_statistic(
    category: WikipediaStatisticCategory,
    rng: random.Random,
    context: GeneratorContext,
    date: datetime.date,
) -> dict:
    """Sort six Wikipedias by a siteinfo statistic.

    The generator ranks all open Wikipedias by the statistic in the snapshot.
    Then it chooses one Wikipedia from each sixth of the category.max_rank
    largest ones.
    """
    snapshot = site_statistics.get_snapshot(context.user_agent, context.cache_dir, date)
    ranked_wikipedias = sorted(
        (
            {**wiki, "value": wiki["statistics"][category.statistic]}
            for wiki in snapshot["wikis"]
            if wiki["project"] == "wiki" and category.statistic in wiki["statistics"]
        ),
        key=lambda wiki: (wiki["value"], wiki["dbname"]),
    )
    largest_wikipedias = ranked_wikipedias[-category.max_rank:]
    for _ in range(MAX_SAMPLE_ATTEMPTS):
        chosen_wikis = sample_across_range(rng, largest_wikipedias)
        if len({wiki["value"] for wiki in chosen_wikis}) < ITEMS_PER_GAME:
            continue
        return {
            "title": category.title,
            "top_label": category.top_label,
            "bottom_label": category.bottom_label,
            "unit": category.unit,
            "order": "descending",
            "as_of": snapshot["date"],
            "items": [
                {
                    "label": f"{wiki['language_name']} Wikipedia",
                    "value": wiki["value"],
                    "url": wiki["url"],
                }
                for wiki in chosen_wikis
            ],
        }
    raise RuntimeError(f"Could not find wikis with different values of '{category.statistic}'.")


def choose_wikis_with_known_order(rng: random.Random, dated_wikis: list[dict]) -> list[dict] | None:
    """Choose ITEMS_PER_GAME wikis whose creation dates do not overlap.

    Look at the wikis in a random order. Keep each wiki whose date does not
    overlap the date of a wiki that is already chosen. Return None if there
    are not enough such wikis.
    """
    chosen_wikis: list[dict] = []
    for wiki in rng.sample(dated_wikis, len(dated_wikis)):
        if not any(
            creation_dates.dates_overlap(wiki["created"], chosen_wiki["created"])
            for chosen_wiki in chosen_wikis
        ):
            chosen_wikis.append(wiki)
            if len(chosen_wikis) == ITEMS_PER_GAME:
                return chosen_wikis
    return None


def generate_projects_by_creation_date(
    rng: random.Random, context: GeneratorContext, date: datetime.date
) -> dict:
    """Sort the Wikimedia projects of one language by the date when they started.

    The generator chooses a language that has at least ITEMS_PER_GAME open
    wikis with a creation date, and then chooses ITEMS_PER_GAME of them.
    """
    snapshot = site_statistics.get_snapshot(context.user_agent, context.cache_dir, date)
    dated_wikis_by_language: dict[str, list[dict]] = {}
    for wiki in snapshot["wikis"]:
        if wiki.get("created") and wiki["project"] in PROJECT_NAMES:
            dated_wikis_by_language.setdefault(wiki["lang"], []).append(wiki)
    playable_languages = sorted(
        language
        for language, dated_wikis in dated_wikis_by_language.items()
        if len(dated_wikis) >= ITEMS_PER_GAME
    )
    rng.shuffle(playable_languages)
    for language in playable_languages:
        dated_wikis = sorted(dated_wikis_by_language[language], key=lambda wiki: wiki["dbname"])
        chosen_wikis = choose_wikis_with_known_order(rng, dated_wikis)
        if chosen_wikis is None:
            continue
        language_name = chosen_wikis[0]["language_name"]
        return {
            "title": f"Sort these {language_name} Wikimedia projects by when they started",
            "top_label": "Oldest",
            "bottom_label": "Newest",
            "order": "ascending",
            "items": [
                {
                    "label": f"{language_name} {PROJECT_NAMES[wiki['project']]}",
                    # The day number of the date. Dates with less precision
                    # use their first day, which is correct because the
                    # chosen dates do not overlap.
                    "value": datetime.date.fromisoformat(wiki["created"]["date"]).toordinal(),
                    "display": creation_dates.format_creation_date(wiki["created"]),
                    "url": wiki["url"],
                }
                for wiki in chosen_wikis
            ],
        }
    raise RuntimeError("No language has enough projects with known creation dates.")


def generate_wikipedias_by_creation_date(
    rng: random.Random, context: GeneratorContext, date: datetime.date
) -> dict:
    """Sort six Wikipedias by the date when they started.

    The generator chooses from the WIKIPEDIA_CREATION_DATE_MAX_RANK largest
    Wikipedias by number of articles that have a creation date.
    """
    snapshot = site_statistics.get_snapshot(context.user_agent, context.cache_dir, date)
    ranked_wikipedias = sorted(
        (
            wiki
            for wiki in snapshot["wikis"]
            if wiki["project"] == "wiki" and "articles" in wiki["statistics"]
        ),
        key=lambda wiki: (wiki["statistics"]["articles"], wiki["dbname"]),
    )
    dated_wikipedias = sorted(
        (
            wiki
            for wiki in ranked_wikipedias[-WIKIPEDIA_CREATION_DATE_MAX_RANK:]
            if wiki.get("created")
        ),
        key=lambda wiki: wiki["dbname"],
    )
    if len(dated_wikipedias) < ITEMS_PER_GAME:
        raise RuntimeError("Not enough Wikipedias have known creation dates.")
    chosen_wikis = choose_wikis_with_known_order(rng, dated_wikipedias)
    if chosen_wikis is None:
        raise RuntimeError("Could not find Wikipedias with creation dates that do not overlap.")
    return {
        "title": "Sort these Wikipedias by when they started",
        "top_label": "Oldest",
        "bottom_label": "Newest",
        "order": "ascending",
        "items": [
            {
                "label": f"{wiki['language_name']} Wikipedia",
                # See generate_projects_by_creation_date.
                "value": datetime.date.fromisoformat(wiki["created"]["date"]).toordinal(),
                "display": creation_dates.format_creation_date(wiki["created"]),
                "url": wiki["url"],
            }
            for wiki in chosen_wikis
        ],
    }


WIKIPEDIA_ARTICLES_CATEGORY = WikipediaStatisticCategory(
    statistic="articles",
    title="Sort these Wikipedias by their number of articles",
    top_label="Most articles",
    bottom_label="Fewest articles",
    unit="articles",
)

# MediaWiki counts a registered user as active if the user did an action
# (for example an edit) in the last 30 days. This is the number on
# Special:Statistics.
WIKIPEDIA_ACTIVE_USERS_CATEGORY = WikipediaStatisticCategory(
    statistic="activeusers",
    title="Sort these Wikipedias by their number of active users",
    top_label="Most active users",
    bottom_label="Fewest active users",
    unit="active users",
)

WIKIPEDIA_ADMINS_CATEGORY = WikipediaStatisticCategory(
    statistic="admins",
    title="Sort these Wikipedias by their number of administrators",
    top_label="Most admins",
    bottom_label="Fewest admins",
    unit="admins",
    # Below about rank 50, many Wikipedias have the same small number of admins.
    max_rank=50,
)

GAME_GENERATORS: dict[str, Callable[[random.Random, GeneratorContext, datetime.date], dict]] = {
    "wikipedias-by-article-count": partial(
        generate_wikipedias_by_statistic, WIKIPEDIA_ARTICLES_CATEGORY
    ),
    "wikipedias-by-active-users": partial(
        generate_wikipedias_by_statistic, WIKIPEDIA_ACTIVE_USERS_CATEGORY
    ),
    "wikipedias-by-admins": partial(generate_wikipedias_by_statistic, WIKIPEDIA_ADMINS_CATEGORY),
    "projects-by-creation-date": generate_projects_by_creation_date,
    "wikipedias-by-creation-date": generate_wikipedias_by_creation_date,
}


def generate_game(
    date: datetime.date,
    context: GeneratorContext,
    generator_name: str | None = None,
    seed: str | None = None,
    excluded_generator_name: str | None = None,
) -> Game:
    """Generate the game for a date.

    The date is the seed for the choice of category and items. The values
    come live from the wikis. If generator_name is given, use that category.
    If seed is given, use it in place of the date, to get a different game.
    If excluded_generator_name is given, do not choose that category.
    """
    rng = random.Random(seed or f"sortable-generator-{date.isoformat()}")
    allowed_generator_names = sorted(
        name for name in GAME_GENERATORS if name != excluded_generator_name
    )
    seeded_generator_name = rng.choice(allowed_generator_names)
    generator_name = generator_name or seeded_generator_name
    definition = GAME_GENERATORS[generator_name](rng, context, date)
    return build_game(definition, date, source=f"generated:{generator_name}")
