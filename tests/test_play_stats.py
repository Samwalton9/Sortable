import datetime
import tempfile
import unittest
from pathlib import Path

from sortable.play_stats import PlayStatsStore

TEST_DATE = datetime.date(2026, 12, 10)


class PlayStatsStoreTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = PlayStatsStore(Path(temp_dir.name) / "stats")

    def test_starts_with_zero_totals(self):
        self.assertEqual(
            self.store.load_totals(TEST_DATE, "game-a"),
            {"1": 0, "2": 0, "3": 0, "4": 0, "5+": 0},
        )

    def test_groups_five_or_more_guesses(self):
        for guess_count in (1, 4, 4, 5, 12, 25):
            self.assertTrue(self.store.record_solve(TEST_DATE, "game-a", guess_count))
        self.assertEqual(
            self.store.load_totals(TEST_DATE, "game-a"),
            {"1": 1, "2": 0, "3": 0, "4": 2, "5+": 3},
        )

    def test_ignores_invalid_guess_counts(self):
        for guess_count in (0, -1, 26, 1000, True, "3", 2.0, None):
            self.assertFalse(self.store.record_solve(TEST_DATE, "game-a", guess_count))
        self.assertFalse(self.store.stats_path(TEST_DATE).exists())

    def test_keeps_games_and_dates_separate(self):
        self.store.record_solve(TEST_DATE, "game-a", 2)
        self.store.record_solve(TEST_DATE, "game-b", 3)
        self.store.record_solve(TEST_DATE + datetime.timedelta(days=1), "game-a", 1)
        self.assertEqual(self.store.load_totals(TEST_DATE, "game-a")["2"], 1)
        self.assertEqual(self.store.load_totals(TEST_DATE, "game-a")["3"], 0)
        self.assertEqual(self.store.load_totals(TEST_DATE, "game-b")["3"], 1)
        self.assertEqual(self.store.load_totals(TEST_DATE, "game-a")["1"], 0)


if __name__ == "__main__":
    unittest.main()
