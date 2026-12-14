import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app as sortable_app
from sortable.games import GameStore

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
