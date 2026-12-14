import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app as sortable_app
from sortable.games import GameStore
from sortable.play_stats import PlayStatsStore

FIRST_GAME_DATE = datetime.date(2026, 12, 1)
TODAY = datetime.date(2026, 12, 10)


def write_manual_game(games_dir: Path, date: datetime.date, title: str, **extra_keys):
    definition = {
        "title": title,
        "top_label": "Largest",
        "bottom_label": "Smallest",
        "items": [{"label": f"Item {value}", "value": value} for value in range(1, 7)],
        **extra_keys,
    }
    (games_dir / f"{date.isoformat()}.json").write_text(json.dumps(definition), encoding="utf-8")


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.games_dir = Path(temp_dir.name) / "games"
        self.games_dir.mkdir()
        self.generate_game = mock.Mock(side_effect=AssertionError("Do not generate a game."))
        store = GameStore(self.games_dir, Path(temp_dir.name) / "cache", self.generate_game)

        for patcher in (
            mock.patch.object(sortable_app, "game_store", store),
            mock.patch.object(sortable_app, "play_stats_store", PlayStatsStore(Path(temp_dir.name) / "stats")),
            mock.patch.object(sortable_app, "today_utc", return_value=TODAY),
            mock.patch.dict(sortable_app.app.config, FIRST_GAME_DATE=FIRST_GAME_DATE, DEBUG=False),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        write_manual_game(self.games_dir, FIRST_GAME_DATE - datetime.timedelta(days=1), "Before the first game")
        write_manual_game(self.games_dir, FIRST_GAME_DATE, "The first game")
        write_manual_game(self.games_dir, TODAY - datetime.timedelta(days=1), "Yesterday's game")
        write_manual_game(self.games_dir, TODAY, "Today's game")
        write_manual_game(self.games_dir, TODAY + datetime.timedelta(days=1), "Tomorrow's game")
        self.client = sortable_app.app.test_client()

    def test_archive_lists_only_published_games(self):
        page = self.client.get("/archive").get_data(as_text=True)
        self.assertIn("Today&#39;s game", page)
        self.assertIn("Yesterday&#39;s game", page)
        self.assertIn("The first game", page)
        self.assertNotIn("Tomorrow&#39;s game", page)
        self.assertNotIn("Before the first game", page)
        self.assertLess(page.index("Yesterday&#39;s game"), page.index("The first game"))

    def test_archive_shows_the_submitter(self):
        write_manual_game(self.games_dir, TODAY, "Today's game", submitted_by="Samwalton9")
        self.assertIn("by Samwalton9", self.client.get("/archive").get_data(as_text=True))

    def test_archive_shows_the_number_of_players(self):
        game_id = sortable_app.game_store.find_existing_game(TODAY).fingerprint()
        for guess_count in (2, 3):
            sortable_app.play_stats_store.record_solve(TODAY, game_id, guess_count)
        page = self.client.get("/archive").get_data(as_text=True)
        self.assertIn("Solved by 2 players", page)
        self.assertEqual(page.count("Solved by"), 1)

    def test_shows_a_past_game(self):
        response = self.client.get("/?date=2026-12-09")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Yesterday&#39;s game", response.get_data(as_text=True))

    def test_does_not_show_a_future_game(self):
        self.assertEqual(self.client.get("/?date=2026-12-11").status_code, 404)

    def test_does_not_show_a_game_before_the_first_game(self):
        self.assertEqual(self.client.get("/?date=2026-11-30").status_code, 404)

    def test_does_not_generate_a_missing_past_game(self):
        self.assertEqual(self.client.get("/?date=2026-12-05").status_code, 404)
        self.generate_game.assert_not_called()

    def test_rejects_an_invalid_date(self):
        self.assertEqual(self.client.get("/?date=yesterday").status_code, 400)

    def test_checks_a_guess_for_a_past_game(self):
        response = self.client.post("/api/guess", json={"date": "2026-12-09", "order": [0, 1, 2, 3, 4, 5]})
        self.assertEqual(response.status_code, 200)

    def test_does_not_check_a_guess_for_a_future_game(self):
        response = self.client.post("/api/guess", json={"date": "2026-12-11", "order": [0, 1, 2, 3, 4, 5]})
        self.assertEqual(response.status_code, 404)


class PlayStatsRecordingTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        games_dir = Path(temp_dir.name) / "games"
        games_dir.mkdir()
        self.game_store = GameStore(games_dir, Path(temp_dir.name) / "cache", mock.Mock())
        self.play_stats_store = PlayStatsStore(Path(temp_dir.name) / "stats")
        for patcher in (
            mock.patch.object(sortable_app, "game_store", self.game_store),
            mock.patch.object(sortable_app, "play_stats_store", self.play_stats_store),
            mock.patch.object(sortable_app, "today_utc", return_value=TODAY),
            mock.patch.dict(sortable_app.app.config, FIRST_GAME_DATE=FIRST_GAME_DATE, DEBUG=False),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        write_manual_game(games_dir, TODAY, "Today's game")
        write_manual_game(games_dir, TODAY - datetime.timedelta(days=1), "Yesterday's game")
        self.client = sortable_app.app.test_client()

    def guess(self, date, solve, guess_count):
        start_order = self.game_store.find_existing_game(date).start_order()
        correct_order = [start_order.index(position) for position in range(len(start_order))]
        return self.client.post("/api/guess", json={
            "date": date.isoformat(),
            "order": correct_order if solve else list(range(len(start_order))),
            "guessCount": guess_count,
        })

    def totals(self, date):
        return self.play_stats_store.load_totals(date, self.game_store.find_existing_game(date).fingerprint())

    def test_records_a_solve_on_the_day(self):
        self.assertTrue(self.guess(TODAY, solve=True, guess_count=3).get_json()["solved"])
        self.assertEqual(self.totals(TODAY)["3"], 1)

    def test_does_not_record_a_guess_that_does_not_solve(self):
        self.assertFalse(self.guess(TODAY, solve=False, guess_count=3).get_json()["solved"])
        self.assertEqual(sum(self.totals(TODAY).values()), 0)

    def test_does_not_record_a_past_game(self):
        self.guess(TODAY - datetime.timedelta(days=1), solve=True, guess_count=2)
        self.assertEqual(sum(self.totals(TODAY - datetime.timedelta(days=1)).values()), 0)

    def test_solves_with_an_invalid_guess_count(self):
        response = self.guess(TODAY, solve=True, guess_count=26)
        self.assertTrue(response.get_json()["solved"])
        self.assertEqual(sum(self.totals(TODAY).values()), 0)

    def test_stats_returns_the_totals_in_order(self):
        for guess_count in (1, 3, 3, 7):
            self.guess(TODAY, solve=True, guess_count=guess_count)
        stats = self.client.get("/api/stats?date=2026-12-10").get_json()
        self.assertEqual(
            stats["groups"],
            [
                {"label": "1", "count": 1},
                {"label": "2", "count": 0},
                {"label": "3", "count": 2},
                {"label": "4", "count": 0},
                {"label": "5+", "count": 1},
            ],
        )
        self.assertEqual(stats["playerCount"], 4)

    def test_stats_for_a_past_game(self):
        stats = self.client.get("/api/stats?date=2026-12-09").get_json()
        self.assertEqual(stats["playerCount"], 0)

    def test_stats_reject_a_future_date(self):
        self.assertEqual(self.client.get("/api/stats?date=2026-12-11").status_code, 404)

    def test_stats_reject_a_date_without_a_game(self):
        self.assertEqual(self.client.get("/api/stats?date=2026-12-05").status_code, 404)

    def test_stats_reject_an_invalid_date(self):
        self.assertEqual(self.client.get("/api/stats?date=today").status_code, 400)

    def test_debug_solution_is_not_available_in_production(self):
        self.assertEqual(self.client.get("/debug/solution?date=2026-12-10").status_code, 404)

    def test_debug_solution_solves_the_game(self):
        with mock.patch.dict(sortable_app.app.config, DEBUG=True):
            solution = self.client.get("/debug/solution?date=2026-12-10").get_json()
        response = self.client.post("/api/guess", json={"date": "2026-12-10", "order": solution["order"]})
        self.assertTrue(response.get_json()["solved"])

    def test_solves_when_the_stats_cannot_be_saved(self):
        with mock.patch.object(self.play_stats_store, "record_solve", side_effect=OSError):
            self.assertTrue(self.guess(TODAY, solve=True, guess_count=2).get_json()["solved"])


class FutureGamesTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.games_dir = Path(temp_dir.name)
        store = GameStore(self.games_dir, self.games_dir / "cache", mock.Mock())
        for patcher in (
            mock.patch.object(sortable_app, "game_store", store),
            mock.patch.object(sortable_app, "today_utc", return_value=TODAY),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = sortable_app.app.test_client()

    def test_lists_future_dates_and_marks_gaps(self):
        for days in (0, 1, 3):
            write_manual_game(self.games_dir, TODAY + datetime.timedelta(days=days), f"Game {days}")
        (self.games_dir / "TEMPLATE.json").write_text("{}", encoding="utf-8")
        self.assertEqual(
            self.client.get("/future").get_data(as_text=True),
            "2026-12-11\n2026-12-12 (generated)\n2026-12-13\n",
        )

    def test_says_when_there_are_no_future_games(self):
        write_manual_game(self.games_dir, TODAY, "Today's game")
        self.assertEqual(self.client.get("/future").get_data(as_text=True), "No future manual games.\n")

if __name__ == "__main__":
    unittest.main()
