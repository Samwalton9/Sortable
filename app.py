"""Flask web app for Sortable."""

from __future__ import annotations

import datetime
import os
from pathlib import Path

import click
from flask import Flask, abort, jsonify, render_template, request, url_for

from sortable import generators, site_statistics
from sortable.games import GameDefinitionError, GameStore

APP_DIR = Path(__file__).resolve().parent

# On Toolforge, TOOL_DATA_DIR is the tool's home directory on NFS. The cache
# must be there: the container file system is not kept between deployments,
# and the web service and the scheduled job do not share it. The manual games
# are there too, because the repository is public and must not show future
# answers. Locally, both directories are in the repository directory.
DATA_DIR = Path(os.environ.get("TOOL_DATA_DIR", APP_DIR))

app = Flask(__name__)
app.config.update(
    # Wikimedia APIs require a User-Agent with contact information.
    # See https://foundation.wikimedia.org/wiki/Policy:User-Agent_policy
    USER_AGENT=os.environ.get(
        "SORTABLE_USER_AGENT",
        "Sortable/1.0 (https://sortable.toolforge.org/; samwalton9@gmail.com)",
    ),
    GAMES_DIR=Path(os.environ.get("SORTABLE_GAMES_DIR", DATA_DIR / "games")),
    CACHE_DIR=Path(os.environ.get("SORTABLE_CACHE_DIR", DATA_DIR / "cache")),
    # The date of game number 1.
    FIRST_GAME_DATE=datetime.date.fromisoformat(
        os.environ.get("SORTABLE_FIRST_GAME_DATE", "2026-12-10")
    ),
    # The link in the share text. If it is empty, the app uses the request URL.
    PUBLIC_URL=os.environ.get("SORTABLE_PUBLIC_URL", ""),
)


def generator_context() -> generators.GeneratorContext:
    return generators.GeneratorContext(
        user_agent=app.config["USER_AGENT"], cache_dir=app.config["CACHE_DIR"]
    )


def generate_game(date: datetime.date):
    return generators.generate_game(date, generator_context())


game_store = GameStore(
    manual_games_dir=app.config["GAMES_DIR"],
    cache_dir=app.config["CACHE_DIR"],
    generate_game=generate_game,
)


def today_utc() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def game_number(date: datetime.date) -> int:
    return (date - app.config["FIRST_GAME_DATE"]).days + 1


def requested_date() -> datetime.date:
    """Return today's date, or the 'date' parameter in debug mode.

    The 'date' parameter lets you preview games locally. It is disabled in
    production, so that players cannot see future games.
    """
    date_param = request.args.get("date")
    if date_param and app.debug:
        try:
            return datetime.date.fromisoformat(date_param)
        except ValueError:
            abort(400)
    return today_utc()


@app.route("/")
def index():
    date = requested_date()
    try:
        game = game_store.get_game(date)
    except Exception:
        app.logger.exception("Could not get the game for %s", date)
        return render_template("error.html"), 503

    game_config = {
        "date": date.isoformat(),
        "number": game_number(date),
        "items": game.public_items(),
        "guessUrl": url_for("check_guess"),
        "shareUrl": app.config["PUBLIC_URL"] or request.url_root,
    }
    return render_template("index.html", game=game, game_config=game_config)


@app.route("/api/guess", methods=["POST"])
def check_guess():
    request_json = request.get_json(silent=True)
    if not isinstance(request_json, dict):
        return jsonify(error="The request body must be a JSON object."), 400
    try:
        date = datetime.date.fromisoformat(str(request_json.get("date")))
        guessed_item_ids = [int(item_id) for item_id in request_json["order"]]
    except (KeyError, TypeError, ValueError):
        return jsonify(error="The request needs a 'date' and an 'order'."), 400

    # Do not give answers for future games.
    if date > today_utc() and not app.debug:
        return jsonify(error="This game is not available yet."), 404
    game = game_store.find_existing_game(date)
    if game is None:
        return jsonify(error="There is no game for this date."), 404

    try:
        correct_positions = game.check_guess(guessed_item_ids)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    response = {"correct": correct_positions, "solved": all(correct_positions)}
    if response["solved"]:
        revealed_items = game.revealed_items()
        response["items"] = {
            str(item_id): {"display": item["display"], "url": item["url"]}
            for item_id, item in revealed_items.items()
        }
        response["unit"] = game.unit
        response["asOf"] = game.as_of
    return jsonify(response)


@app.after_request
def set_response_headers(response):
    response.headers["Referrer-Policy"] = "no-referrer"
    # The game changes each day. Browsers must not show an old game from their cache.
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.cli.command("generate")
@click.option("--date", "date_text", help="Date in YYYY-MM-DD format. Default: today (UTC).")
def generate_command(date_text: str | None):
    """Get or generate the game for a date, and save it in the cache."""
    date = datetime.date.fromisoformat(date_text) if date_text else today_utc()
    game = game_store.get_game(date)
    click.echo(f"{date} ({game.source}): {game.title}")
    for position, item in enumerate(game.items, start=1):
        click.echo(f"  {position}. {item['label']}: {item['display']}")


@app.cli.command("refresh-statistics")
def refresh_statistics_command():
    """Get the statistics of all open wikis again, and save them."""
    snapshot = site_statistics.refresh_snapshot(
        app.config["USER_AGENT"], app.config["CACHE_DIR"], today_utc()
    )
    click.echo(f"Saved the statistics of {len(snapshot['wikis'])} wikis.")


@app.cli.command("check-games")
def check_games_command():
    """Validate all manual game files in the games directory."""
    game_paths = sorted(app.config["GAMES_DIR"].glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].json"))
    problem_count = 0
    for path in game_paths:
        try:
            game_store.load_manual_game(datetime.date.fromisoformat(path.stem))
            click.echo(f"OK      {path.name}")
        except (GameDefinitionError, ValueError) as error:
            problem_count += 1
            click.echo(f"INVALID {path.name}: {error}")
    click.echo(f"{len(game_paths)} files, {problem_count} invalid.")
    if problem_count:
        raise SystemExit(1)
