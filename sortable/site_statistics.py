"""Keep a snapshot of the siteinfo statistics and creation dates of all open wikis.

A snapshot has one request for each open wiki, and one more for each wiki
without a creation date on Wikidata, so it takes some minutes to make. The
generators use the snapshot again until it is SNAPSHOT_MAX_AGE_DAYS old. The
game shows the date of the snapshot.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import tempfile
from pathlib import Path

from . import creation_dates, wiki_api

logger = logging.getLogger(__name__)

# Make a new snapshot when the snapshot is this number of days old.
SNAPSHOT_MAX_AGE_DAYS = 7

# If more than this share of the statistics requests fail, stop.
MAX_FAILED_REQUEST_SHARE = 0.1

SNAPSHOT_FILE_NAME = "site-statistics.json"

# Change this number when the snapshot gets new data, so that the app makes
# a new snapshot.
SNAPSHOT_FORMAT_VERSION = 2

# The siteinfo statistics that the categories use. The API always returns all
# statistics, but the snapshot keeps only these. To add a category with a
# different statistic, add the statistic here. See
# https://www.mediawiki.org/wiki/API:Siteinfo#statistics
SNAPSHOT_STATISTICS = ("articles", "activeusers", "admins")


def snapshot_path(cache_dir: Path) -> Path:
    return cache_dir / SNAPSHOT_FILE_NAME


def make_snapshot(user_agent: str, today: datetime.date) -> dict:
    """Get the siteinfo statistics and creation dates of all open wikis.

    Return a dict with the keys "date" (the date of the snapshot) and
    "wikis". Each wiki has the keys of wiki_api.fetch_open_wikis(),
    "statistics", which has the SNAPSHOT_STATISTICS, and "created", which is
    a creation date (see creation_dates.py) or None. Leave out the wikis where
    the statistics request fails.
    """
    open_wikis = wiki_api.fetch_open_wikis(user_agent)
    wikidata_creation_dates = creation_dates.fetch_wikidata_creation_dates(user_agent)
    wikis_with_statistics = []
    for wiki in open_wikis:
        try:
            site_statistics = wiki_api.fetch_site_statistics(wiki["url"], user_agent)
        except (wiki_api.WikiApiError, KeyError) as error:
            logger.warning("Could not get the statistics of %s: %s", wiki["dbname"], error)
            continue
        kept_statistics = {
            statistic: site_statistics[statistic]
            for statistic in SNAPSHOT_STATISTICS
            if statistic in site_statistics
        }
        wikis_with_statistics.append(
            {
                **wiki,
                "statistics": kept_statistics,
                "created": wikidata_creation_dates.get(wiki["dbname"])
                or fetch_creation_date_from_log(wiki, user_agent),
            }
        )
    failed_count = len(open_wikis) - len(wikis_with_statistics)
    if failed_count > len(open_wikis) * MAX_FAILED_REQUEST_SHARE:
        raise wiki_api.WikiApiError(f"The statistics requests failed for {failed_count} wikis.")
    return {
        "date": today.isoformat(),
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "statistics": list(SNAPSHOT_STATISTICS),
        "wikis": wikis_with_statistics,
    }


def fetch_creation_date_from_log(wiki: dict, user_agent: str) -> dict | None:
    try:
        first_log_event = wiki_api.fetch_first_log_event(wiki["url"], user_agent)
    except (wiki_api.WikiApiError, KeyError) as error:
        logger.warning("Could not get the first log entry of %s: %s", wiki["dbname"], error)
        return None
    return creation_dates.creation_date_from_log(first_log_event)


def save_snapshot(snapshot: dict, cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    file_descriptor, temp_path = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")
    with os.fdopen(file_descriptor, "w", encoding="utf-8") as temp_file:
        json.dump(snapshot, temp_file, ensure_ascii=False)
    os.replace(temp_path, snapshot_path(cache_dir))


def load_snapshot(cache_dir: Path) -> dict | None:
    path = snapshot_path(cache_dir)
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as snapshot_file:
        return json.load(snapshot_file)


def refresh_snapshot(user_agent: str, cache_dir: Path, today: datetime.date) -> dict:
    """Make a new snapshot, save it, and return it."""
    logger.info("Making a new snapshot of the statistics of all open wikis")
    snapshot = make_snapshot(user_agent, today)
    save_snapshot(snapshot, cache_dir)
    return snapshot


def get_snapshot(user_agent: str, cache_dir: Path, today: datetime.date) -> dict:
    """Return the saved snapshot.

    Make a new snapshot if there is none, if it is too old, or if it does not
    have all the data that the categories use (for example, after a new
    category). If a new snapshot fails, but there is an old snapshot that has
    all the data, use the old snapshot.
    """
    snapshot = load_snapshot(cache_dir)
    has_all_data = snapshot is not None and (
        snapshot.get("format_version") == SNAPSHOT_FORMAT_VERSION
        and set(SNAPSHOT_STATISTICS) <= set(snapshot.get("statistics", []))
    )
    if has_all_data:
        snapshot_age = today - datetime.date.fromisoformat(snapshot["date"])
        if snapshot_age.days < SNAPSHOT_MAX_AGE_DAYS:
            return snapshot
    try:
        return refresh_snapshot(user_agent, cache_dir, today)
    except wiki_api.WikiApiError:
        if not has_all_data:
            raise
        logger.exception("Could not make a new snapshot. The old snapshot is used.")
        return snapshot
