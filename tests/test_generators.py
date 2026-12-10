import random
import unittest

from sortable.generators import sample_across_range
from sortable.wiki_api import retry_delay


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


class RetryDelayTest(unittest.TestCase):
    def test_uses_retry_after_header(self):
        self.assertEqual(retry_delay("5", 0), 5)

    def test_doubles_default_delay(self):
        self.assertEqual(retry_delay(None, 1), 2 * retry_delay(None, 0))

    def test_does_not_shorten_long_retry_after(self):
        self.assertEqual(retry_delay("3600", 0), 3600)


if __name__ == "__main__":
    unittest.main()
