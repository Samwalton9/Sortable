"""Small client for the MediaWiki Action API.

The client follows the Wikimedia rules for API clients:
https://wikitech.wikimedia.org/wiki/Robot_policy,
https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits and
https://www.mediawiki.org/wiki/API:Etiquette

- It sends one request at a time, and at most MAX_REQUESTS_PER_MINUTE.
- It sends a User-Agent with contact information, and asks for gzip.
- It sends maxlag. After a 429, a 503 or a maxlag error, it waits as long as
  Retry-After says before it tries again.
"""

from __future__ import annotations

import gzip
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

REQUEST_TIMEOUT_SECONDS = 15

# Unauthenticated clients with a compliant User-Agent can send 200 requests
# per minute. Requests from Toolforge are exempt, but the client uses a
# lower limit everywhere, so that it also works locally.
MAX_REQUESTS_PER_MINUTE = 180

# Tell the wikis to refuse the request when database replication lag is
# higher than this number of seconds. See
# https://www.mediawiki.org/wiki/Manual:Maxlag_parameter
MAXLAG_SECONDS = 5

# When a wiki answers with a status code in RETRYABLE_STATUS_CODES or a
# maxlag error, wait and try again this number of times.
MAX_RETRIES = 3

# 429: Too Many Requests. 503: Service Unavailable, for example when a
# database server has too much load.
RETRYABLE_STATUS_CODES = (429, 503)

# The wait before the first retry, if the response has no Retry-After header.
# The wait doubles for each retry. The rate limit documentation asks for at
# least 5 seconds.
DEFAULT_RETRY_DELAY_SECONDS = 5

# If Retry-After asks for a longer wait than this, stop and do not try again.
MAX_RETRY_DELAY_SECONDS = 120

META_API_URL = "https://meta.wikimedia.org/w/api.php"

WIKIDATA_QUERY_URL = "https://query.wikidata.org/sparql"

# The library part of the User-Agent, for example "Python-urllib/3.13".
FRAMEWORK_USER_AGENT = f"Python-urllib/{sys.version_info.major}.{sys.version_info.minor}"

# One lock and one time stamp for all threads, so that requests stay serial
# and below the rate limit.
request_lock = threading.Lock()
last_request_time = 0.0


class WikiApiError(Exception):
    """The API request failed or returned an error."""


class RetryableApiError(WikiApiError):
    """The wiki asked the client to wait and try again."""

    def __init__(self, message: str, retry_after_header: str | None):
        super().__init__(message)
        self.retry_after_header = retry_after_header


def send_request(request: urllib.request.Request) -> dict:
    """Send one request, with the rate limit, and return the decoded JSON."""
    global last_request_time
    with request_lock:
        wait_seconds = last_request_time + 60 / MAX_REQUESTS_PER_MINUTE - time.monotonic()
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                response_body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    response_body = gzip.decompress(response_body)
                retry_after_header = response.headers.get("Retry-After")
        except urllib.error.HTTPError as error:
            if error.code in RETRYABLE_STATUS_CODES:
                raise RetryableApiError(str(error), error.headers.get("Retry-After")) from error
            raise
        finally:
            last_request_time = time.monotonic()
    response_json = json.loads(response_body)
    if response_json.get("error", {}).get("code") == "maxlag":
        raise RetryableApiError("Database replication lag is too high.", retry_after_header)
    return response_json


def api_get(api_url: str, params: dict, user_agent: str) -> dict:
    """Send a GET request to an api.php endpoint and return the decoded JSON."""
    query = urllib.parse.urlencode(
        {**params, "format": "json", "formatversion": "2", "maxlag": MAXLAG_SECONDS}
    )
    request = urllib.request.Request(
        f"{api_url}?{query}",
        headers={
            "User-Agent": f"{user_agent} {FRAMEWORK_USER_AGENT}",
            "Accept-Encoding": "gzip",
        },
    )
    for retry_count in range(MAX_RETRIES + 1):
        try:
            response_json = send_request(request)
            break
        except RetryableApiError as error:
            delay_seconds = retry_delay(error.retry_after_header, retry_count)
            if retry_count == MAX_RETRIES or delay_seconds > MAX_RETRY_DELAY_SECONDS:
                raise WikiApiError(f"Request to {api_url} failed: {error}") from error
            time.sleep(delay_seconds)
        except (OSError, ValueError) as error:
            raise WikiApiError(f"Request to {api_url} failed: {error}") from error
    if "error" in response_json:
        raise WikiApiError(f"API error from {api_url}: {response_json['error']}")
    return response_json


def sparql_query(query: str, user_agent: str) -> list[dict]:
    """Send a SPARQL query to the Wikidata Query Service and return the result rows."""
    request = urllib.request.Request(
        f"{WIKIDATA_QUERY_URL}?{urllib.parse.urlencode({'query': query})}",
        headers={
            "User-Agent": f"{user_agent} {FRAMEWORK_USER_AGENT}",
            "Accept": "application/sparql-results+json",
            "Accept-Encoding": "gzip",
        },
    )
    for retry_count in range(MAX_RETRIES + 1):
        try:
            return send_request(request)["results"]["bindings"]
        except RetryableApiError as error:
            delay_seconds = retry_delay(error.retry_after_header, retry_count)
            if retry_count == MAX_RETRIES or delay_seconds > MAX_RETRY_DELAY_SECONDS:
                raise WikiApiError(f"Wikidata query failed: {error}") from error
            time.sleep(delay_seconds)
        except (OSError, ValueError, KeyError) as error:
            raise WikiApiError(f"Wikidata query failed: {error}") from error
    raise WikiApiError("Wikidata query failed.")


def retry_delay(retry_after_header: str | None, retry_count: int) -> float:
    """Return the number of seconds to wait before the next retry.

    Use the Retry-After header if it has a number of seconds.
    """
    try:
        return max(float(retry_after_header), 0)
    except (TypeError, ValueError):
        return DEFAULT_RETRY_DELAY_SECONDS * 2**retry_count


def fetch_open_wikis(user_agent: str) -> list[dict]:
    """Return the open language wikis from the site matrix.

    Each wiki is a dict with the keys "dbname", "url", "lang",
    "language_name" and "project". The project is the site matrix code, for
    example "wiki" for Wikipedia or "wiktionary" for Wiktionary.
    """
    sitematrix = api_get(
        META_API_URL,
        {
            "action": "sitematrix",
            "smtype": "language",
            "smstate": "all",
            "smlangprop": "code|localname|site",
            "smsiteprop": "url|dbname|code",
            "smlimit": "max",
        },
        user_agent,
    )["sitematrix"]
    open_wikis = []
    for key, language in sitematrix.items():
        if key == "count":
            continue
        for site in language.get("site", []):
            if site.get("closed"):
                continue
            open_wikis.append(
                {
                    "dbname": site["dbname"],
                    "url": site["url"],
                    "lang": language["code"],
                    "language_name": language.get("localname", language["code"]),
                    "project": site["code"],
                }
            )
    return sorted(open_wikis, key=lambda wiki: wiki["dbname"])


def fetch_first_log_event(wiki_url: str, user_agent: str) -> dict | None:
    """Return the oldest log entry of a wiki (with "timestamp" and "type"), or None."""
    response_json = api_get(
        f"{wiki_url}/w/api.php",
        {
            "action": "query",
            "list": "logevents",
            "ledir": "newer",
            "lelimit": "1",
            "leprop": "timestamp|type",
        },
        user_agent,
    )
    log_events = response_json["query"]["logevents"]
    return log_events[0] if log_events else None


def fetch_site_statistics(wiki_url: str, user_agent: str) -> dict:
    """Return the siteinfo statistics of a wiki (articles, edits, admins...)."""
    response_json = api_get(
        f"{wiki_url}/w/api.php",
        {"action": "query", "meta": "siteinfo", "siprop": "statistics"},
        user_agent,
    )
    return response_json["query"]["statistics"]
