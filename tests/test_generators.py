import datetime
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sortable.generators import (
    GAME_GENERATORS,
    WIKIPEDIA_ACTIVE_USERS_CATEGORY,
    WIKIPEDIA_ADMINS_CATEGORY,
    PROJECT_NAMES,
    WIKIPEDIA_CREATION_DATE_MAX_RANK,
    GeneratorContext,
    generate_game,
    generate_wikipedias_by_statistic,
    sample_across_range,
)
from sortable.site_statistics import (
    SNAPSHOT_MAX_AGE_DAYS,
    SNAPSHOT_STATISTICS,
    get_snapshot,
    make_snapshot,
)
from sortable.wiki_api import WikiApiError, retry_delay


class SampleAcrossRangeTest(unittest.TestCase):
    def test_chooses_one_entry_from_each_sixth(self):
        ranked_entries = [{"value": value} for value in range(300)]
        for seed in range(50):
            chosen_entries = sample_across_range(random.Random(seed), ranked_entries)
            chosen_values = [entry["value"] for entry in chosen_entries]
            self.assertEqual(
                [value // 50 for value in chosen_values], [0, 1, 2, 3, 4, 5]
            )

    def test_works_with_uneven_groups(self):
        ranked_entries = [{"value": value} for value in range(13)]
        chosen_entries = sample_across_range(random.Random(1), ranked_entries)
        self.assertEqual(len({entry["value"] for entry in chosen_entries}), 6)

    def test_rejects_too_few_entries(self):
        with self.assertRaises(ValueError):
            sample_across_range(random.Random(1), [{"value": 1}])


def make_fake_wikis(count):
    """Return fake Wikipedias, and one fake Wiktionary that is larger than all of them."""
    fake_wikipedias = [
        {
            "dbname": f"wiki{index:03d}",
            "url": f"https://wiki{index:03d}.example.org",
            "lang": f"l{index}",
            "language_name": f"Language {index}",
            "project": "wiki",
        }
        for index in range(count)
    ]
    fake_wiktionary = {
        "dbname": "wiktionary999",
        "url": "https://wiki999.example.org",
        "lang": "l999",
        "language_name": "Language 999",
        "project": "wiktionary",
    }
    # A language with six sister projects, which have creation dates.
    fake_sister_projects = [
        {
            "dbname": f"xx{project}",
            "url": f"https://wiki{900 + index}.example.org",
            "lang": "xx",
            "language_name": "Fakish",
            "project": project,
        }
        for index, project in enumerate(FAKE_SISTER_PROJECT_CODES)
    ]
    return fake_wikipedias + [fake_wiktionary] + fake_sister_projects


FAKE_SISTER_PROJECT_CODES = (
    "wiktionary", "wikibooks", "wikiquote", "wikisource", "wikiversity", "wikivoyage"
)

FAKE_WIKIDATA_CREATION_DATES = {
    f"xx{project}": {"date": f"{2004 + index}-03-01", "precision": "day", "source": "wikidata"}
    for index, project in enumerate(FAKE_SISTER_PROJECT_CODES)
}
# Each fake Wikipedia started one day after the one before it.
FAKE_WIKIDATA_CREATION_DATES.update(
    {
        f"wiki{index:03d}": {
            "date": (datetime.date(2001, 1, 1) + datetime.timedelta(days=index)).isoformat(),
            "precision": "day",
            "source": "wikidata",
        }
        for index in range(300)
    }
)


def fake_site_statistics(wiki_url, user_agent):
    # The wiki number gives different values for each statistic.
    wiki_number = int(wiki_url.removeprefix("https://wiki")[:3])
    return {
        "articles": 1000 * wiki_number + 1,
        "activeusers": 10 * wiki_number + 1,
        "admins": wiki_number + 1,
        "edits": 99999,
    }


TEST_DATE = datetime.date(2026, 12, 10)


@mock.patch("sortable.wiki_api.fetch_first_log_event", return_value=None)
@mock.patch(
    "sortable.creation_dates.fetch_wikidata_creation_dates",
    return_value=FAKE_WIKIDATA_CREATION_DATES,
)
@mock.patch("sortable.wiki_api.fetch_site_statistics", side_effect=fake_site_statistics)
@mock.patch("sortable.wiki_api.fetch_open_wikis", return_value=make_fake_wikis(300))
class WikipediaStatisticGeneratorTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = GeneratorContext(user_agent="test", cache_dir=Path(self.temp_dir.name))

    def tearDown(self):
        self.temp_dir.cleanup()

    def generate_active_users_definition(self):
        return generate_wikipedias_by_statistic(
            WIKIPEDIA_ACTIVE_USERS_CATEGORY, random.Random(1), self.context, TEST_DATE
        )

    def test_uses_the_statistic_of_the_category(self, *mocks):
        definition = self.generate_active_users_definition()
        self.assertEqual(definition["title"], WIKIPEDIA_ACTIVE_USERS_CATEGORY.title)
        self.assertEqual(definition["as_of"], TEST_DATE.isoformat())
        for item in definition["items"]:
            wiki_number = int(item["url"].removeprefix("https://wiki")[:3])
            self.assertEqual(item["value"], 10 * wiki_number + 1)

    def test_chooses_only_from_the_largest_wikipedias(self, *mocks):
        definition = self.generate_active_users_definition()
        smallest_allowed_value = 10 * (300 - WIKIPEDIA_ACTIVE_USERS_CATEGORY.max_rank) + 1
        for item in definition["items"]:
            self.assertGreaterEqual(item["value"], smallest_allowed_value)
            # The Wiktionary is larger, but it is not a Wikipedia.
            self.assertNotEqual(item["url"], "https://wiki999.example.org")

    def test_uses_the_rank_limit_of_the_category(self, *mocks):
        definition = generate_wikipedias_by_statistic(
            WIKIPEDIA_ADMINS_CATEGORY, random.Random(1), self.context, TEST_DATE
        )
        smallest_allowed_value = (300 - WIKIPEDIA_ADMINS_CATEGORY.max_rank) + 1
        for item in definition["items"]:
            self.assertGreaterEqual(item["value"], smallest_allowed_value)

    def test_each_generator_makes_a_valid_game(self, *mocks):
        for generator_name, generator in GAME_GENERATORS.items():
            definition = generator(random.Random(1), self.context, TEST_DATE)
            self.assertEqual(len(definition["items"]), 6, generator_name)

    def test_generate_game_uses_the_given_category(self, *mocks):
        for generator_name in GAME_GENERATORS:
            game = generate_game(TEST_DATE, self.context, generator_name)
            self.assertEqual(game.source, f"generated:{generator_name}")
            # Only the statistics categories show the date of the snapshot.
            if generator_name.endswith("-by-creation-date"):
                self.assertEqual(game.as_of, "")
            else:
                self.assertEqual(game.as_of, TEST_DATE.isoformat())

    def test_uses_the_snapshot_again(self, fetch_open_wikis, fetch_site_statistics, *mocks):
        generate_game(TEST_DATE, self.context, "wikipedias-by-article-count", seed="a")
        request_count = fetch_site_statistics.call_count
        later_date = TEST_DATE + datetime.timedelta(days=SNAPSHOT_MAX_AGE_DAYS - 1)
        game = generate_game(later_date, self.context, "wikipedias-by-active-users", seed="b")
        self.assertEqual(fetch_site_statistics.call_count, request_count)
        self.assertEqual(game.as_of, TEST_DATE.isoformat())

    def test_refreshes_an_old_snapshot(self, fetch_open_wikis, fetch_site_statistics, *mocks):
        generate_game(TEST_DATE, self.context, "wikipedias-by-article-count")
        request_count = fetch_site_statistics.call_count
        later_date = TEST_DATE + datetime.timedelta(days=SNAPSHOT_MAX_AGE_DAYS)
        game = generate_game(later_date, self.context, "wikipedias-by-article-count")
        self.assertGreater(fetch_site_statistics.call_count, request_count)
        self.assertEqual(game.as_of, later_date.isoformat())

    def test_refreshes_a_snapshot_without_a_new_statistic(
        self, fetch_open_wikis, fetch_site_statistics, *mocks
    ):
        with mock.patch("sortable.site_statistics.SNAPSHOT_STATISTICS", ("articles",)):
            generate_game(TEST_DATE, self.context, "wikipedias-by-article-count")
        request_count = fetch_site_statistics.call_count
        game = generate_game(TEST_DATE, self.context, "wikipedias-by-admins")
        self.assertGreater(fetch_site_statistics.call_count, request_count)
        self.assertEqual(game.source, "generated:wikipedias-by-admins")

    def test_creation_date_game_sorts_projects_of_one_language(self, *mocks):
        game = generate_game(TEST_DATE, self.context, "projects-by-creation-date")
        self.assertEqual(game.title, "Sort these Fakish Wikimedia projects by when they started")
        self.assertEqual(game.top_label, "Oldest")
        # The fake projects started one year apart, in the order of FAKE_SISTER_PROJECT_CODES.
        self.assertEqual(
            [item["label"] for item in game.items],
            [f"Fakish {PROJECT_NAMES[project]}" for project in FAKE_SISTER_PROJECT_CODES],
        )
        self.assertEqual(game.items[0]["display"], "1 March 2004")

    def test_wikipedia_creation_date_game_uses_the_largest_wikipedias(self, *mocks):
        game = generate_game(TEST_DATE, self.context, "wikipedias-by-creation-date")
        self.assertEqual(game.title, "Sort these Wikipedias by when they started")
        self.assertEqual(game.sort_direction, "ascending")
        values = [item["value"] for item in game.items]
        self.assertEqual(values, sorted(values))
        # The fake Wikipedias with the most articles are wiki200 to wiki299.
        oldest_allowed_value = datetime.date(2001, 1, 1).toordinal() + 300 - WIKIPEDIA_CREATION_DATE_MAX_RANK
        for item in game.items:
            self.assertTrue(item["label"].endswith(" Wikipedia"))
            self.assertGreaterEqual(item["value"], oldest_allowed_value)

    def test_seed_changes_the_game(self, *mocks):
        chosen_labels = {
            tuple(
                item["label"]
                for item in generate_game(
                    TEST_DATE, self.context, "wikipedias-by-article-count", seed=seed
                ).items
            )
            for seed in ("a", "b", "c")
        }
        self.assertGreater(len(chosen_labels), 1)

    def test_generate_game_uses_all_categories(self, *mocks):
        generator_sources = {
            generate_game(datetime.date(2026, 12, 1) + datetime.timedelta(days=offset), self.context).source
            for offset in range(20)
        }
        self.assertEqual(
            generator_sources, {f"generated:{name}" for name in GAME_GENERATORS}
        )

    def test_generate_game_does_not_use_the_excluded_category(self, *mocks):
        for offset in range(20):
            date = datetime.date(2026, 12, 1) + datetime.timedelta(days=offset)
            seeded_game = generate_game(date, self.context)
            excluded_generator_name = seeded_game.source.removeprefix("generated:")
            game = generate_game(
                date, self.context, excluded_generator_name=excluded_generator_name
            )
            self.assertNotEqual(game.source, seeded_game.source)


@mock.patch("sortable.wiki_api.fetch_first_log_event", return_value=None)
@mock.patch("sortable.creation_dates.fetch_wikidata_creation_dates", return_value={})
@mock.patch("sortable.wiki_api.fetch_open_wikis", return_value=make_fake_wikis(20))
class SnapshotTest(unittest.TestCase):
    def test_leaves_out_a_few_failed_wikis(self, *mocks):
        def fail_for_one_wiki(wiki_url, user_agent):
            if wiki_url == "https://wiki003.example.org":
                raise WikiApiError("failed")
            return fake_site_statistics(wiki_url, user_agent)

        with mock.patch("sortable.wiki_api.fetch_site_statistics", side_effect=fail_for_one_wiki):
            with self.assertLogs("sortable.site_statistics", level="WARNING"):
                snapshot = make_snapshot("test", TEST_DATE)
        self.assertEqual(len(snapshot["wikis"]), len(make_fake_wikis(20)) - 1)

    def test_uses_the_old_snapshot_when_a_new_one_fails(self, *mocks):
        with tempfile.TemporaryDirectory() as cache_dir_name:
            cache_dir = Path(cache_dir_name)
            with mock.patch("sortable.wiki_api.fetch_site_statistics", side_effect=fake_site_statistics):
                old_snapshot = get_snapshot("test", cache_dir, TEST_DATE)
            later_date = TEST_DATE + datetime.timedelta(days=SNAPSHOT_MAX_AGE_DAYS)
            with mock.patch("sortable.wiki_api.fetch_site_statistics", side_effect=WikiApiError("failed")):
                with self.assertLogs("sortable.site_statistics", level="WARNING"):
                    snapshot = get_snapshot("test", cache_dir, later_date)
            self.assertEqual(snapshot, old_snapshot)

    def test_keeps_only_the_used_statistics(self, *mocks):
        with mock.patch("sortable.wiki_api.fetch_site_statistics", side_effect=fake_site_statistics):
            snapshot = make_snapshot("test", TEST_DATE)
        for wiki in snapshot["wikis"]:
            self.assertEqual(set(wiki["statistics"]), set(SNAPSHOT_STATISTICS))

    def test_stops_when_many_wikis_fail(self, *mocks):
        with mock.patch("sortable.wiki_api.fetch_site_statistics", side_effect=WikiApiError("failed")):
            with self.assertRaises(WikiApiError), self.assertLogs("sortable.site_statistics", level="WARNING"):
                make_snapshot("test", TEST_DATE)


class RetryDelayTest(unittest.TestCase):
    def test_uses_retry_after_header(self):
        self.assertEqual(retry_delay("5", 0), 5)

    def test_doubles_default_delay(self):
        self.assertEqual(retry_delay(None, 1), 2 * retry_delay(None, 0))

    def test_does_not_shorten_long_retry_after(self):
        self.assertEqual(retry_delay("3600", 0), 3600)


if __name__ == "__main__":
    unittest.main()
