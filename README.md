# Sortable

A daily game for Wikimedians, like [Disorderly](https://playdisorderly.com/),
with Wikimedia statistics. Each day, all players get the same 6 items to sort.
When you submit a guess, the items in the correct position lock in place.
When all items are in order, you get a result to share.

Sortable collects no data about players. Progress for each day is kept only
in the player's browser (`localStorage`), so a player cannot play the same
day again in that browser.

## How games are chosen

1. If `games/YYYY-MM-DD.json` exists for today (UTC), Sortable uses it. On
   Toolforge, that directory is in the tool's home directory, not in this
   repository, so that future answers stay private. See
   [games/README.md](games/README.md) for the format and where to put the
   files.
2. If not, Sortable generates a game from one of the categories in
   `sortable/generators.py`. The date is the seed, and the numbers come live
   from the wikis. To spread the items over the full range, the generator
   gets the values of all candidates (for example, the article count of
   every open Wikipedia), ranks them, and chooses one from each sixth of the
   ranking. For Wikipedias, only the 100 largest are candidates
   (`MAX_WIKIPEDIA_RANK`), so that players know them. This takes 2 to 4 minutes, because of the API rate limits. The
   scheduled job (or else the first request of the day) generates the game
   and saves it in `cache/YYYY-MM-DD.json`. All players then get the same
   numbers.

The answers stay on the server. The page gets the items without their values,
and `POST /api/guess` tells the client which positions are correct.

## Run locally

```
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/flask --app app run --debug
```

Open http://127.0.0.1:5000/. In debug mode, `?date=YYYY-MM-DD` shows the game
for another date.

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
toolforge jobs run --wait --image tool-sortable/tool-sortable:latest --mount=all --command generate-game first-game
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
