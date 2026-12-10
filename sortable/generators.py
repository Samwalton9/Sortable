"""Generate a game automatically when there is no manual game for a date.

Each generator is a function that takes a random number generator and a
GeneratorContext, and returns a game definition in the same format as a
manual game file (see games/README.md). To add a category, write a generator
and add it to GAME_GENERATORS.
"""

from __future__ import annotations

import datetime
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass

from . import wiki_api
from .games import ITEMS_PER_GAME, Game, build_game

logger = logging.getLogger(__name__)

# If more than this share of the statistics requests fail, stop.
MAX_FAILED_REQUEST_SHARE = 0.1

# Choose Wikipedias only from this number of the largest ones. Most
# Wikipedias are small, and players do not know them.
MAX_WIKIPEDIA_RANK = 100

# If the chosen wikis have the same value, choose again. Stop after this
# number of attempts.
MAX_SAMPLE_ATTEMPTS = 5


@dataclass(frozen=True)
class GeneratorContext:
    user_agent: str


def fetch_statistic_for_wikis(wikis: list[dict], statistic: str, user_agent: str) -> list[dict]:
    """Get one siteinfo statistic for each wiki.

    Return copies of the wikis with the statistic in "value". Leave out the
    wikis where the request fails. The requests are sent one after the
    other, because parallel requests to many wikis get rate limited.
    """
    wikis_with_values = []
    for wiki in wikis:
        try:
            value = wiki_api.fetch_site_statistics(wiki["url"], user_agent)[statistic]
        except (wiki_api.WikiApiError, KeyError) as error:
            logger.warning("Could not get %s for %s: %s", statistic, wiki["dbname"], error)
            continue
        wikis_with_values.append({**wiki, "value": value})
    if len(wikis) - len(wikis_with_values) > len(wikis) * MAX_FAILED_REQUEST_SHARE:
        raise wiki_api.WikiApiError(f"Too many requests for '{statistic}' failed.")
    return wikis_with_values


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


def generate_wikipedias_by_article_count(
    rng: random.Random, context: GeneratorContext, date: datetime.date
) -> dict:
    """Sort six Wikipedias by their number of articles.

    The generator gets the article count of all open Wikipedias and ranks
    them. Then it chooses one Wikipedia from each sixth of the
    MAX_WIKIPEDIA_RANK largest ones.
    """
    open_wikipedias = wiki_api.fetch_open_wikis("wiki", context.user_agent)
    ranked_wikipedias = sorted(
        fetch_statistic_for_wikis(open_wikipedias, "articles", context.user_agent),
        key=lambda wiki: (wiki["value"], wiki["dbname"]),
    )
    largest_wikipedias = ranked_wikipedias[-MAX_WIKIPEDIA_RANK:]
    for _ in range(MAX_SAMPLE_ATTEMPTS):
        chosen_wikis = sample_across_range(rng, largest_wikipedias)
        if len({wiki["value"] for wiki in chosen_wikis}) < ITEMS_PER_GAME:
            continue
        return {
            "title": "Sort these Wikipedias by their number of articles",
            "top_label": "Most articles",
            "bottom_label": "Fewest articles",
            "unit": "articles",
            "order": "descending",
            "items": [
                {
                    "label": f"{wiki['language_name']} Wikipedia",
                    "value": wiki["value"],
                    "url": wiki["url"],
                }
                for wiki in chosen_wikis
            ],
        }
    raise RuntimeError("Could not find wikis with different article counts.")


GAME_GENERATORS: dict[str, Callable[[random.Random, GeneratorContext, datetime.date], dict]] = {
    "wikipedias-by-article-count": generate_wikipedias_by_article_count,
}


def generate_game(date: datetime.date, context: GeneratorContext) -> Game:
    """Generate the game for a date.

    The date is the seed for the choice of category and items. The values
    come live from the wikis.
    """
    rng = random.Random(f"sortable-generator-{date.isoformat()}")
    generator_name = rng.choice(sorted(GAME_GENERATORS))
    definition = GAME_GENERATORS[generator_name](rng, context, date)
    return build_game(definition, date, source=f"generated:{generator_name}")
