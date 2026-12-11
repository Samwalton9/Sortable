import datetime
import json
import tempfile
import unittest
from pathlib import Path

from sortable.games import GameDefinitionError, GameStore, build_game

TEST_DATE = datetime.date(2026, 12, 10)


def make_definition(**overrides):
    definition = {
        "title": "Sort these numbers",
        "top_label": "Largest",
        "bottom_label": "Smallest",
        "items": [{"label": f"Item {value}", "value": value} for value in (3, 1, 6, 2, 5, 4)],
    }
    definition.update(overrides)
    return definition


class BuildGameTest(unittest.TestCase):
    def test_sorts_descending_by_default(self):
        game = build_game(make_definition(), TEST_DATE, source="test")
        self.assertEqual([item["value"] for item in game.items], [6, 5, 4, 3, 2, 1])

    def test_sorts_ascending(self):
        game = build_game(make_definition(order="ascending"), TEST_DATE, source="test")
        self.assertEqual([item["value"] for item in game.items], [1, 2, 3, 4, 5, 6])

    def test_formats_display_value(self):
        definition = make_definition()
        definition["items"][0]["value"] = 1234567
        game = build_game(definition, TEST_DATE, source="test")
        self.assertEqual(game.items[0]["display"], "1,234,567")

    def test_rejects_wrong_item_count(self):
        definition = make_definition()
        definition["items"].pop()
        with self.assertRaises(GameDefinitionError):
            build_game(definition, TEST_DATE, source="test")

    def test_rejects_tied_values(self):
        definition = make_definition()
        definition["items"][0]["value"] = 1
        with self.assertRaises(GameDefinitionError):
            build_game(definition, TEST_DATE, source="test")

    def test_rejects_missing_value(self):
        definition = make_definition()
        del definition["items"][0]["value"]
        with self.assertRaises(GameDefinitionError):
            build_game(definition, TEST_DATE, source="test")

    def test_note_is_optional(self):
        self.assertEqual(build_game(make_definition(), TEST_DATE, source="test").note, "")
        game = build_game(make_definition(note="A short note."), TEST_DATE, source="test")
        self.assertEqual(game.note, "A short note.")

    def test_submitter_links_to_meta_user_page(self):
        game = build_game(make_definition(submitted_by="Sam Walton"), TEST_DATE, source="manual")
        self.assertEqual(game.submitted_by, "Sam Walton")
        self.assertEqual(game.submitter_url, "https://meta.wikimedia.org/wiki/User:Sam_Walton")

    def test_submitter_is_optional(self):
        game = build_game(make_definition(), TEST_DATE, source="manual")
        self.assertEqual(game.submitted_by, "")
        self.assertEqual(game.submitter_url, "")

    def test_rejects_invalid_as_of_date(self):
        with self.assertRaises(GameDefinitionError):
            build_game(make_definition(as_of="last week"), TEST_DATE, source="test")

    def test_rejects_unknown_order(self):
        with self.assertRaises(GameDefinitionError):
            build_game(make_definition(order="sideways"), TEST_DATE, source="test")


class GameTest(unittest.TestCase):
    def setUp(self):
        self.game = build_game(make_definition(), TEST_DATE, source="test")

    def test_start_order_has_no_item_in_correct_position(self):
        for day_offset in range(200):
            game = build_game(
                make_definition(), TEST_DATE + datetime.timedelta(days=day_offset), source="test"
            )
            start_order = game.start_order()
            self.assertEqual(sorted(start_order), list(range(6)))
            self.assertTrue(all(index != position for position, index in enumerate(start_order)))

    def test_start_order_is_the_same_for_the_same_date(self):
        other_game = build_game(make_definition(), TEST_DATE, source="test")
        self.assertEqual(self.game.start_order(), other_game.start_order())

    def test_public_items_have_no_values(self):
        for public_item in self.game.public_items():
            self.assertEqual(set(public_item), {"id", "label"})

    def test_start_order_guess_is_all_wrong(self):
        self.assertEqual(self.game.check_guess(list(range(6))), [False] * 6)

    def test_correct_guess(self):
        start_order = self.game.start_order()
        correct_item_ids = [start_order.index(index) for index in range(6)]
        self.assertEqual(self.game.check_guess(correct_item_ids), [True] * 6)

    def test_partly_correct_guess(self):
        start_order = self.game.start_order()
        correct_item_ids = [start_order.index(index) for index in range(6)]
        guessed_item_ids = correct_item_ids.copy()
        guessed_item_ids[0], guessed_item_ids[1] = guessed_item_ids[1], guessed_item_ids[0]
        self.assertEqual(self.game.check_guess(guessed_item_ids), [False, False] + [True] * 4)

    def test_fingerprint_changes_with_the_game(self):
        other_definition = make_definition()
        other_definition["items"][0]["label"] = "Other item"
        other_game = build_game(other_definition, TEST_DATE, source="test")
        same_game = build_game(make_definition(), TEST_DATE, source="test")
        self.assertEqual(self.game.fingerprint(), same_game.fingerprint())
        self.assertNotEqual(self.game.fingerprint(), other_game.fingerprint())

    def test_rejects_invalid_guess(self):
        for guessed_item_ids in ([0, 1, 2], [0, 0, 1, 2, 3, 4], [0, 1, 2, 3, 4, 9]):
            with self.assertRaises(ValueError):
                self.game.check_guess(guessed_item_ids)


class GameStoreTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.games_dir = Path(self.temp_dir.name) / "games"
        self.cache_dir = Path(self.temp_dir.name) / "cache"
        self.games_dir.mkdir()
        self.generate_count = 0
        self.excluded_generator_names = []

    def tearDown(self):
        self.temp_dir.cleanup()

    def generate_game(self, date, excluded_generator_name=None):
        self.generate_count += 1
        self.excluded_generator_names.append(excluded_generator_name)
        return build_game(make_definition(title="Generated"), date, source="generated:test")

    def make_store(self):
        return GameStore(self.games_dir, self.cache_dir, self.generate_game)

    def test_uses_manual_game(self):
        manual_path = self.games_dir / f"{TEST_DATE.isoformat()}.json"
        manual_path.write_text(json.dumps(make_definition(title="Manual")))
        game = self.make_store().get_game(TEST_DATE)
        self.assertEqual(game.title, "Manual")
        self.assertEqual(game.source, "manual")
        self.assertEqual(self.generate_count, 0)

    def test_generates_and_caches_game(self):
        first_game = self.make_store().get_game(TEST_DATE)
        second_game = self.make_store().get_game(TEST_DATE)
        self.assertEqual(self.generate_count, 1)
        self.assertEqual(first_game, second_game)
        self.assertEqual(second_game.source, "generated:test")

    def test_cache_keeps_ascending_order(self):
        store = GameStore(
            self.games_dir,
            self.cache_dir,
            lambda date, excluded_generator_name=None: build_game(
                make_definition(order="ascending"), date, source="generated:test"
            ),
        )
        generated_game = store.get_game(TEST_DATE)
        self.assertEqual(store.load_cached_game(TEST_DATE), generated_game)

    def test_first_saved_game_wins(self):
        store = self.make_store()
        first_game = store.save_cached_game(self.generate_game(TEST_DATE))
        later_game = build_game(make_definition(title="Later"), TEST_DATE, source="generated:test")
        self.assertEqual(store.save_cached_game(later_game), first_game)
        self.assertEqual(list(self.cache_dir.glob("*.tmp")), [])

    def test_replace_saved_game(self):
        store = self.make_store()
        store.save_cached_game(self.generate_game(TEST_DATE))
        later_game = build_game(make_definition(title="Later"), TEST_DATE, source="generated:test")
        self.assertEqual(store.save_cached_game(later_game, replace=True), later_game)
        self.assertEqual(store.load_cached_game(TEST_DATE).title, "Later")
        self.assertEqual(list(self.cache_dir.glob("*.tmp")), [])

    def test_save_and_load_practice_game(self):
        store = self.make_store()
        practice_game = build_game(make_definition(title="Practice"), TEST_DATE, source="generated:test")
        practice_game_id = store.save_practice_game(practice_game)
        self.assertEqual(store.load_practice_game(practice_game_id), practice_game)
        # A practice game is not a daily game.
        self.assertIsNone(store.find_existing_game(TEST_DATE))

    def test_rejects_invalid_practice_game_id(self):
        store = self.make_store()
        for practice_game_id in ("../games/2026-12-10", "ABCDEF123456", ""):
            with self.assertRaises(ValueError):
                store.load_practice_game(practice_game_id)

    def test_cache_keeps_note(self):
        store = self.make_store()
        game = build_game(make_definition(note="A short note."), TEST_DATE, source="generated:test")
        store.save_cached_game(game)
        self.assertEqual(store.load_cached_game(TEST_DATE).note, "A short note.")

    def test_find_existing_game_does_not_generate(self):
        self.assertIsNone(self.make_store().find_existing_game(TEST_DATE))
        self.assertEqual(self.generate_count, 0)

    def test_excludes_the_category_of_the_day_before(self):
        store = self.make_store()
        store.get_game(TEST_DATE - datetime.timedelta(days=1))
        store.get_game(TEST_DATE)
        self.assertEqual(self.excluded_generator_names, [None, "test"])

    def test_does_not_exclude_a_category_after_a_manual_game(self):
        previous_date = TEST_DATE - datetime.timedelta(days=1)
        manual_path = self.games_dir / f"{previous_date.isoformat()}.json"
        manual_path.write_text(json.dumps(make_definition(title="Manual")))
        store = self.make_store()
        store.get_game(previous_date)
        store.get_game(TEST_DATE)
        self.assertEqual(self.excluded_generator_names, [None])

    def test_template_is_valid(self):
        template_path = Path(__file__).resolve().parent.parent / "games" / "TEMPLATE.json"
        build_game(json.loads(template_path.read_text()), TEST_DATE, source="manual")


if __name__ == "__main__":
    unittest.main()
