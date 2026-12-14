"""Flask web app for Sortable."""

from __future__ import annotations

import datetime
import os
import secrets
from pathlib import Path

import click
from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

from sortable import generators, site_statistics
from sortable.games import GameDefinitionError, GameStore
from sortable.play_stats import PlayStatsStore

APP_DIR = Path(__file__).resolve().parent

# On Toolforge, TOOL_DATA_DIR is the tool's home directory on NFS. The cache
# must be there: the container file system is not kept between deployments,
# and the web service and the scheduled job do not share it. The manual games
# are there too, because the repository is public and must not show future
# answers. The play statistics are there too. Locally, all three directories
# are in the repository directory.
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
    # The anonymous totals of the guess counts of solved games.
    STATS_DIR=Path(os.environ.get("SORTABLE_STATS_DIR", DATA_DIR / "stats")),
    # The date of game number 1.
    FIRST_GAME_DATE=datetime.date.fromisoformat(
        os.environ.get("SORTABLE_FIRST_GAME_DATE", "2026-12-11")
    ),
    # The link in the share text. If it is empty, the app uses the request URL.
    PUBLIC_URL=os.environ.get("SORTABLE_PUBLIC_URL", ""),
)


# The other games by the same author. The header menu and the message after
# a solved game link to them. The icon is the path of an SVG icon in a
# 20 by 20 view box.
OTHER_GAMES = [
    {
        "name": "Adminguessr",
        "url": "https://adminguessr.toolforge.org/",
        # A magnifying glass.
        "icon": "M12.2 13.6a7 7 0 1 1 1.4-1.4l5.4 5.4-1.4 1.4zM3 8a5 5 0 1 0 10 0A5 5 0 0 0 3 8",
    },
]


@app.context_processor
def add_other_games():
    return {"other_games": OTHER_GAMES}


def generator_context() -> generators.GeneratorContext:
    return generators.GeneratorContext(
        user_agent=app.config["USER_AGENT"], cache_dir=app.config["CACHE_DIR"]
    )


def generate_game(
    date: datetime.date,
    generator_name: str | None = None,
    excluded_generator_name: str | None = None,
):
    return generators.generate_game(
        date,
        generator_context(),
        generator_name,
        excluded_generator_name=excluded_generator_name,
    )


game_store = GameStore(
    manual_games_dir=app.config["GAMES_DIR"],
    cache_dir=app.config["CACHE_DIR"],
    generate_game=generate_game,
)

play_stats_store = PlayStatsStore(app.config["STATS_DIR"])


def today_utc() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def game_number(date: datetime.date) -> int:
    return (date - app.config["FIRST_GAME_DATE"]).days + 1


def is_published(date: datetime.date) -> bool:
    """Return whether players can see the game for a date.

    Players can see today's game and past games, but not future games.
    """
    return app.config["FIRST_GAME_DATE"] <= date <= today_utc()


def requested_date() -> datetime.date:
    """Return the 'date' parameter, or today's date if there is none.

    Players use the 'date' parameter to play past games from the archive.
    In debug mode, it also lets you preview future games locally.
    """
    date_param = request.args.get("date")
    if not date_param:
        return today_utc()
    try:
        date = datetime.date.fromisoformat(date_param)
    except ValueError:
        abort(400)
    if not is_published(date) and not app.debug:
        abort(404)
    return date


def load_practice_game_or_404(practice_game_id: str):
    """Return a practice game. Practice games exist only in debug mode."""
    if not app.debug:
        abort(404)
    try:
        game = game_store.load_practice_game(practice_game_id)
    except ValueError:
        abort(404)
    if game is None:
        abort(404)
    return game


@app.route("/")
def index():
    practice_game_id = request.args.get("practice")
    if practice_game_id:
        game = load_practice_game_or_404(practice_game_id)
        date = game.date
    else:
        date = requested_date()
        try:
            # Do not generate a game for a past date that has none. Its
            # values would come from a newer snapshot than that date.
            if date < today_utc() and not app.debug:
                game = game_store.find_existing_game(date)
            else:
                game = game_store.get_game(date)
        except Exception:
            app.logger.exception("Could not get the game for %s", date)
            return render_template("error.html"), 503
        if game is None:
            abort(404)

    is_archived_game = not practice_game_id and date < today_utc()
    game_config = {
        "date": date.isoformat(),
        "gameId": game.fingerprint(),
        "number": game_number(date),
        "items": game.public_items(),
        "guessUrl": url_for("check_guess"),
        "statsUrl": url_for("game_stats"),
        "shareUrl": app.config["PUBLIC_URL"] or request.url_root,
        "practiceId": practice_game_id,
        "isArchived": is_archived_game,
        # Only in debug mode: the page gets a button that solves the game.
        "solutionUrl": url_for("debug_solution") if app.debug else None,
    }
    return render_template(
        "index.html",
        game=game,
        game_config=game_config,
        practice_game_id=practice_game_id,
        is_archived_game=is_archived_game,
        practice_categories=sorted(generators.GAME_GENERATORS) if app.debug else [],
    )


@app.route("/info")
def info():
    return render_template("info.html")


@app.route("/archive")
def archive():
    """List today's game and the past games, the newest first."""
    archived_games = []
    date = today_utc()
    while date >= app.config["FIRST_GAME_DATE"]:
        try:
            game = game_store.find_existing_game(date)
        except Exception:
            app.logger.exception("Could not load the game for %s", date)
            game = None
        if game:
            try:
                player_count = sum(play_stats_store.load_totals(date, game.fingerprint()).values())
            except Exception:
                app.logger.exception("Could not load the play statistics for %s", date)
                player_count = 0
            archived_games.append(
                {
                    "date": date.isoformat(),
                    "number": game_number(date),
                    "title": game.title,
                    "gameId": game.fingerprint(),
                    "submittedBy": game.submitted_by,
                    "playerCount": player_count,
                    "isToday": date == today_utc(),
                }
            )
        date -= datetime.timedelta(days=1)
    return render_template("archive.html", archived_games=archived_games)


@app.route("/future")
def future_games():
    """List the future dates up to the latest manual game, as plain text.

    No page links here. The maintainer uses it to see when the manual games
    end. A date without a manual game gets a generated game. The page shows
    only dates, not games.
    """
    manual_game_dates = game_store.manual_game_dates()
    date = today_utc() + datetime.timedelta(days=1)
    date_lines = []
    while manual_game_dates and date <= max(manual_game_dates):
        date_lines.append(date.isoformat() if date in manual_game_dates else f"{date.isoformat()} (generated)")
        date += datetime.timedelta(days=1)
    page_text = "\n".join(date_lines) if date_lines else "No future manual games."
    return f"{page_text}\n", {"Content-Type": "text/plain; charset=utf-8"}


@app.route("/debug/new-game", methods=["POST"])
def new_practice_game():
    """Generate a new game of one category, to prototype it locally."""
    if not app.debug:
        abort(404)
    generator_name = request.form.get("category")
    if generator_name not in generators.GAME_GENERATORS:
        abort(400)
    game = generators.generate_game(
        today_utc(), generator_context(), generator_name, seed=secrets.token_hex(8)
    )
    return redirect(url_for("index", practice=game_store.save_practice_game(game)))


@app.route("/debug/solution")
def debug_solution():
    """Return the correct order of the item ids, to test a solve locally."""
    if not app.debug:
        abort(404)
    practice_game_id = request.args.get("practice")
    if practice_game_id:
        game = load_practice_game_or_404(practice_game_id)
    else:
        try:
            game = game_store.find_existing_game(datetime.date.fromisoformat(request.args.get("date", "")))
        except ValueError:
            abort(400)
    if game is None:
        abort(404)
    start_order = game.start_order()
    return jsonify(order=[start_order.index(position) for position in range(len(start_order))])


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

    if request_json.get("practiceId"):
        game = load_practice_game_or_404(str(request_json["practiceId"]))
    # Do not give answers for future games.
    elif not is_published(date) and not app.debug:
        return jsonify(error="This game is not available yet."), 404
    else:
        game = game_store.find_existing_game(date)
    if game is None:
        return jsonify(error="There is no game for this date."), 404

    try:
        correct_positions = game.check_guess(guessed_item_ids)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    response = {"correct": correct_positions, "solved": all(correct_positions)}
    if response["solved"]:
        # Count only the solves on the day of the game, not the solves of
        # practice games or of past games from the archive.
        if not request_json.get("practiceId") and date == today_utc():
            record_solve(date, game.fingerprint(), request_json.get("guessCount"))
        revealed_items = game.revealed_items()
        response["items"] = {
            str(item_id): {"display": item["display"], "url": item["url"]}
            for item_id, item in revealed_items.items()
        }
        response["unit"] = game.unit
        response["asOf"] = game.as_of
    return jsonify(response)


@app.route("/api/stats")
def game_stats():
    """Return the guess count totals of the solves on the day of a game."""
    try:
        date = datetime.date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        return jsonify(error="The request needs a 'date'."), 400
    if not is_published(date) and not app.debug:
        return jsonify(error="This game is not available yet."), 404
    try:
        game = game_store.find_existing_game(date)
        totals = game and play_stats_store.load_totals(date, game.fingerprint())
    except Exception:
        app.logger.exception("Could not load the play statistics for %s", date)
        return jsonify(error="The statistics could not be loaded."), 503
    if game is None:
        return jsonify(error="There is no game for this date."), 404
    # A list keeps the groups in order.
    return jsonify(
        groups=[{"label": group, "count": count} for group, count in totals.items()],
        playerCount=sum(totals.values()),
    )


def record_solve(date: datetime.date, game_id: str, guess_count) -> None:
    """Add a solve to the play statistics. An error does not stop the guess check."""
    try:
        play_stats_store.record_solve(date, game_id, guess_count)
    except Exception:
        app.logger.exception("Could not record a solve for %s", date)


@app.after_request
def set_response_headers(response):
    response.headers["Referrer-Policy"] = "no-referrer"
    # The game changes each day. Browsers must not show an old game from their cache.
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.cli.command("generate")
@click.option("--date", "date_text", help="Date in YYYY-MM-DD format. Default: today (UTC).")
@click.option(
    "--category",
    type=click.Choice(sorted(generators.GAME_GENERATORS)),
    help="Generate a game of this category. Default: the category for the date.",
)
@click.option("--replace", is_flag=True, help="Replace the saved game for the date.")
def generate_command(date_text: str | None, category: str | None, replace: bool):
    """Get or generate the game for a date, and save it in the cache.

    To play a game of one category locally, generate it for a date, then
    open /?date=YYYY-MM-DD with the app in debug mode.
    """
    date = datetime.date.fromisoformat(date_text) if date_text else today_utc()
    if game_store.load_manual_game(date):
        click.echo(f"{date} has a manual game. The manual game replaces a generated game.")
        game = game_store.load_manual_game(date)
    elif category or replace:
        if not replace and game_store.load_cached_game(date):
            raise click.UsageError(f"{date} already has a saved game. Add --replace to replace it.")
        game = game_store.save_cached_game(
            generate_game(
                date,
                category,
                excluded_generator_name=game_store.previous_generator_name(date),
            ),
            replace=True,
        )
    else:
        game = game_store.get_game(date)
    click.echo(f"{date} ({game.source}): {game.title}")
    if game.note:
        click.echo(f"  Note: {game.note}")
    if game.submitted_by:
        click.echo(f"  Submitted by: {game.submitted_by}")
    for position, item in enumerate(game.items, start=1):
        click.echo(f"  {position}. {item['label']}: {item['display']}")
    click.echo(f"Play it with the app in debug mode: /?date={date.isoformat()}")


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
