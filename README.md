# Sortable

A daily game for Wikimedians, like [Disorderly](https://playdisorderly.com/),
with Wikimedia statistics. Each day, all players get the same 6 items to sort.
When you submit a guess, the items in the correct position lock in place.
When all items are in order, you get a result to share.

Sortable collects no personal data about players. Progress for each day is
kept only in the player's browser (`localStorage`), so a player cannot play
the same day again in that browser. When a player solves the game on its day,
the server adds one to a total for the number of guesses, but does not store
any other per-player data. After a solve, a button opens a dialog that shows
these totals as a histogram (`GET /api/stats?date=YYYY-MM-DD`).

The archive page (`/archive`) lists today's game and all past games, so that
players can play the days that they missed. A past game opens at
`/?date=YYYY-MM-DD`. Future dates give a 404, and so does a past date
without a saved game: Sortable does not generate games for past dates.

## How games are chosen

1. If `games/YYYY-MM-DD.json` exists for today (UTC), Sortable uses it. On
   Toolforge, that directory is in the tool's home directory, not in this
   repository, so that future answers stay private. See
   [games/README.md](games/README.md) for the format and where to put the
   files.
2. If not, Sortable generates a game from one of the categories in
   `sortable/generators.py`. The date is the seed. To spread the items over
   the full range, the generator ranks all candidates (for example, every
   open Wikipedia by article count) and chooses one from each sixth of the
   ranking. For Wikipedias, only the largest are candidates, so that players
   know them: the 100 largest by default, and the 50 with the most admins
   for the admins category (`max_rank` of each category). The scheduled job (or
   else the first request of the day) generates the game and saves it in
   `cache/YYYY-MM-DD.json`. All players then get the same numbers.

The values come from a snapshot of the
[siteinfo statistics](https://www.mediawiki.org/wiki/API:Siteinfo#statistics)
of all open language wikis, in `cache/site-statistics.json`. The snapshot
keeps only the statistics that the categories use (`SNAPSHOT_STATISTICS` in
`sortable/site_statistics.py`). It also has the date when each wiki started, for the
category that sorts the projects of one language. That date comes from the
Wikidata inception date (P571) of the wiki, or else from the oldest log entry
of the wiki if that entry can be trusted. See `sortable/creation_dates.py` for
the rules. A language is playable when 6 of its projects have a date, so a
new inception date on Wikidata can make more languages playable. When the snapshot
is 7 days old, the next generated game makes a new one first. This sends one
request to each of about 800 wikis, and one more to each wiki without a
Wikidata date, so it takes about 10 minutes, because of the API
rate limits. With a snapshot, a game generates immediately. When a game is
solved, the page shows the date of the snapshot.

The answers stay on the server. The page gets the items without their values,
and `POST /api/guess` tells the client which positions are correct.

## Run locally

```
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/flask --app app run --debug
```

Open http://127.0.0.1:5000/. In debug mode, `?date=YYYY-MM-DD` shows the game
for any date, also a future date.

To prototype a category, use the "Prototype a category" panel at the bottom
of the page. It is only there in debug mode. Each button generates a new game
of that category with a random selection, separate from the daily games. If
there is no statistics snapshot yet, the first game makes one, which takes
some minutes. To make or update the snapshot before you start:

```
venv/bin/flask --app app refresh-statistics
```

To play a game of one category for a date from the command line, generate it,
then open that date:

```
venv/bin/flask --app app generate --date 2026-12-25 --category wikipedias-by-active-users --replace
```

Then open http://127.0.0.1:5000/?date=2026-12-25. `--replace` replaces a game
that is already saved for the date. `flask --app app generate --help` lists the
categories.

Other commands:

```
venv/bin/flask --app app check-games          # Validate the manual game files
venv/bin/flask --app app generate --date 2026-12-25   # Generate and cache a game
python3 -m unittest discover -s tests -t .    # Run the tests
```

## Wikimedia API rules

The API client in `sortable/wiki_api.py` follows the
[Robot policy](https://wikitech.wikimedia.org/wiki/Robot_policy), the
[rate limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits) and
[API:Etiquette](https://www.mediawiki.org/wiki/API:Etiquette): one request at
a time (also across processes, with a lock file in `cache/`), at most 180
requests per minute (the limit is 200 for a compliant User-Agent; Toolforge
is exempt), a User-Agent with contact information, gzip, `maxlag`, and the
full wait that `Retry-After` asks for after a 429 or 503.

## Configuration

Set these environment variables if the defaults do not fit:

| Variable | Default | Description |
| --- | --- | --- |
| `SORTABLE_USER_AGENT` | `Sortable/1.0 (https://sortable.toolforge.org/; samwalton9@gmail.com)` | User-Agent for requests to the Wikimedia APIs. It must have contact information, as the [User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:User-Agent_policy) says. |
| `SORTABLE_FIRST_GAME_DATE` | `2026-12-10` | The date of game #1. |
| `SORTABLE_PUBLIC_URL` | the request URL | The link in the share text. |
| `SORTABLE_GAMES_DIR` | `$TOOL_DATA_DIR/games` on Toolforge, else `games/` | The directory of the manual games. |
| `SORTABLE_CACHE_DIR` | `$TOOL_DATA_DIR/cache` on Toolforge, else `cache/` | The directory of the generated games. |
| `SORTABLE_STATS_DIR` | `$TOOL_DATA_DIR/stats` on Toolforge, else `stats/` | The directory of the play statistics. |

## Deploy on Toolforge

Sortable uses the Toolforge
[Build Service](https://wikitech.wikimedia.org/wiki/Help:Toolforge/Building_container_images)
and [components](https://wikitech.wikimedia.org/wiki/Help:Toolforge/Deploy_your_tool):

- `Procfile` gives the commands: `web` runs the app with Gunicorn, and
  `generate-game` generates the day's game. The Gunicorn timeout is 600
  seconds, so that a request can wait for a new game if the scheduled job
  did not make it.
- `.python-version` gives the Python version.
- `toolforge.yaml` defines two components: the web service, and a scheduled
  job that generates each game at 00:00 UTC. Both mount NFS, because the game
  cache (`$TOOL_DATA_DIR/cache`) and the manual games
  (`$TOOL_DATA_DIR/games`) are in the tool's home directory.

The Build Service builds from the public repository at
https://github.com/Samwalton9/Sortable.

First deployment:

```
ssh login.toolforge.org
become sortable
toolforge envvars create SORTABLE_FIRST_GAME_DATE 2026-12-10   # optional
curl https://raw.githubusercontent.com/Samwalton9/Sortable/main/toolforge.yaml | toolforge config create
toolforge deploy create
toolforge jobs run --wait --image tool-sortable/web:latest --mount=all --command generate-game first-game
```

The last command generates today's game, so that the first player does not
wait for it.

To deploy a new version, run `toolforge deploy create`. To deploy on each
push to `main`, create a deploy token with `toolforge deploy token create`,
add it in GitHub as the repository secret `TOOLS_DEPLOY_TOKEN`, and add a
workflow such as `.github/workflows/deploy.yml`:

```yaml
name: Deploy to Toolforge
on:
  push:
    branches: [main]
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - run: >
          curl --fail-with-body -X POST
          "https://api.svc.toolforge.org/components/v1/tool/sortable/deployment?token=${{ secrets.TOOLS_DEPLOY_TOKEN }}"
```

Manual games are not part of a deployment. See
[games/README.md](games/README.md).

To read the logs: `toolforge webservice buildservice logs -f` and
`toolforge jobs logs generate-game`.

## Codex

`static/codex/` contains the CSS of [Codex](https://doc.wikimedia.org/codex/)
v2.8.0, copied from `resources/lib/codex` in MediaWiki core (GPL-2.0-or-later,
see `static/codex/LICENSE`). `codex-design-tokens.css` is made from the light
and dark theme mixins in `resources/lib/codex-design-tokens`. Dark mode
follows the setting of the operating system or browser. The page loads no
files from other sites.

## Authors

Sortable is by [Samwalton9](https://en.wikipedia.org/wiki/User:Samwalton9).
The code was co-authored by Claude Opus 5.5, an AI model by Anthropic.

## License

Sortable is under the [MIT License](LICENSE). The Codex files in
`static/codex/` keep their own license (GPL-2.0-or-later).
