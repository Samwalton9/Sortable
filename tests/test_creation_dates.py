import unittest

from sortable.creation_dates import (
    choose_inception,
    creation_date_from_log,
    dates_overlap,
    format_creation_date,
)


def make_date(date_text, precision="day", source="wikidata"):
    return {"date": date_text, "precision": precision, "source": source}


class DatesOverlapTest(unittest.TestCase):
    def test_different_days_do_not_overlap(self):
        self.assertFalse(dates_overlap(make_date("2004-06-12"), make_date("2004-06-13")))

    def test_year_overlaps_a_day_in_the_year(self):
        self.assertTrue(dates_overlap(make_date("2004-01-01", "year"), make_date("2004-06-12")))

    def test_month_does_not_overlap_a_day_in_another_month(self):
        self.assertFalse(dates_overlap(make_date("2004-05-01", "month"), make_date("2004-06-12")))


class ChooseInceptionTest(unittest.TestCase):
    def test_uses_the_most_precise_date_that_agrees(self):
        chosen_date = choose_inception([make_date("2003-01-01", "year"), make_date("2003-06-12")])
        self.assertEqual(chosen_date["date"], "2003-06-12")

    def test_returns_none_when_dates_do_not_agree(self):
        self.assertIsNone(choose_inception([make_date("2001-05-11"), make_date("2001-11-06")]))


class CreationDateFromLogTest(unittest.TestCase):
    def test_trusts_a_new_account_after_2006(self):
        creation_date = creation_date_from_log({"timestamp": "2013-02-06T10:00:00Z", "type": "newusers"})
        self.assertEqual(creation_date, make_date("2013-02-06", source="log"))

    def test_does_not_trust_an_old_entry(self):
        self.assertIsNone(creation_date_from_log({"timestamp": "2005-09-11T10:00:00Z", "type": "newusers"}))

    def test_does_not_trust_other_types(self):
        # For example, Wikivoyages have upload and import entries from before they started.
        self.assertIsNone(creation_date_from_log({"timestamp": "2007-08-25T10:00:00Z", "type": "upload"}))

    def test_no_log_entry(self):
        self.assertIsNone(creation_date_from_log(None))


class FormatCreationDateTest(unittest.TestCase):
    def test_formats_each_precision(self):
        self.assertEqual(format_creation_date(make_date("2001-05-11")), "11 May 2001")
        self.assertEqual(format_creation_date(make_date("2001-05-01", "month")), "May 2001")
        self.assertEqual(format_creation_date(make_date("2001-01-01", "year")), "2001")


if __name__ == "__main__":
    unittest.main()
