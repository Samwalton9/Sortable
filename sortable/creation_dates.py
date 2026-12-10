"""Find the date when each wiki started.

No single source has correct dates for all wikis:

- Wikidata has an inception date (P571) for many wikis, but not for all.
- The oldest log entry of a wiki is correct for wikis that started in 2006
  or later, if the entry is an account creation or a wiki creation. Older
  wikis have no log entries from before about 2005, and some wikis have log
  entries that were imported from other sites.
- The oldest edit is not correct for many wikis, because of imported pages.
  This module does not use it.

A creation date is a dict with the keys "date" (YYYY-MM-DD), "precision"
("day", "month" or "year") and "source" ("wikidata" or "log").
"""

from __future__ import annotations

import datetime
import logging

from . import wiki_api

logger = logging.getLogger(__name__)

# Wikidata time precisions. See https://www.wikidata.org/wiki/Help:Dates#Precision
WIKIDATA_PRECISIONS = {9: "year", 10: "month", 11: "day"}

# Trust the oldest log entry only if it is one of these types...
TRUSTED_FIRST_LOG_TYPES = ("newusers", "create")

# ...and from this date or later. The account creation log started in
# September 2005, so an older entry does not show when the wiki started.
FIRST_TRUSTED_LOG_DATE = "2006-01-01"

INCEPTION_QUERY = """
SELECT ?dbname ?inception ?precision WHERE {
  ?wiki wdt:P1800 ?dbname ;
        p:P571 ?statement .
  ?statement a wikibase:BestRank ;
             psv:P571 ?timeNode .
  ?timeNode wikibase:timeValue ?inception ;
            wikibase:timePrecision ?precision .
}
"""


def truncate_date(date_text: str, precision: str) -> str:
    """Return the part of a YYYY-MM-DD date that the precision makes sure of."""
    return date_text[: {"year": 4, "month": 7, "day": 10}[precision]]


def less_precise(first_precision: str, second_precision: str) -> str:
    precision_order = ["year", "month", "day"]
    return min(first_precision, second_precision, key=precision_order.index)


def dates_overlap(first_date: dict, second_date: dict) -> bool:
    """Return true if the two dates can be the same day.

    For example, "2004" overlaps "12 June 2004", so the order of the two
    is not known.
    """
    precision = less_precise(first_date["precision"], second_date["precision"])
    return truncate_date(first_date["date"], precision) == truncate_date(
        second_date["date"], precision
    )


def choose_inception(inception_dates: list[dict]) -> dict | None:
    """Choose one date from the best-rank Wikidata values of a wiki.

    Use the most precise value if all values agree with it. If the values do
    not agree, return None, because the date is not known.
    """
    precision_order = ["year", "month", "day"]
    most_precise_date = max(
        inception_dates, key=lambda date: precision_order.index(date["precision"])
    )
    if all(dates_overlap(most_precise_date, date) for date in inception_dates):
        return most_precise_date
    return None


def fetch_wikidata_creation_dates(user_agent: str) -> dict[str, dict]:
    """Return the Wikidata inception date of each wiki, by database name."""
    inception_dates_by_dbname: dict[str, list[dict]] = {}
    for row in wiki_api.sparql_query(INCEPTION_QUERY, user_agent):
        precision = WIKIDATA_PRECISIONS.get(int(row["precision"]["value"]))
        if precision is None:
            continue
        inception_dates_by_dbname.setdefault(row["dbname"]["value"], []).append(
            {"date": row["inception"]["value"][:10], "precision": precision, "source": "wikidata"}
        )
    creation_dates = {}
    for dbname, inception_dates in inception_dates_by_dbname.items():
        chosen_date = choose_inception(inception_dates)
        if chosen_date is None:
            logger.info("The Wikidata inception dates of %s do not agree", dbname)
        else:
            creation_dates[dbname] = chosen_date
    return creation_dates


def creation_date_from_log(first_log_event: dict | None) -> dict | None:
    """Return the creation date that the oldest log entry shows, if it can be trusted."""
    if first_log_event is None or first_log_event["type"] not in TRUSTED_FIRST_LOG_TYPES:
        return None
    log_date = first_log_event["timestamp"][:10]
    if log_date < FIRST_TRUSTED_LOG_DATE:
        return None
    return {"date": log_date, "precision": "day", "source": "log"}


def format_creation_date(creation_date: dict) -> str:
    """Return the date as text, for example "11 May 2001", "May 2001" or "2001"."""
    date = datetime.date.fromisoformat(creation_date["date"])
    month_name = date.strftime("%B")
    if creation_date["precision"] == "day":
        return f"{date.day} {month_name} {date.year}"
    if creation_date["precision"] == "month":
        return f"{month_name} {date.year}"
    return str(date.year)
