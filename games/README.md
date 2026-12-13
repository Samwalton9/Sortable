# Manual games

A manual game is a file named `YYYY-MM-DD.json`, for example
`2026-12-25.json`. On that date (UTC), Sortable shows the manual game. On a
date without a manual game, Sortable generates a game automatically.

Copy `TEMPLATE.json` to start. Files that do not have a date as their name
are ignored.

## Where to put the files

The repository is public, so **do not commit manual games**: everyone could
read the answers before the date. `.gitignore` blocks dated files in this
directory.

- **Locally**, put them in this directory.
- **On Toolforge**, put them in `games/` in the tool's home directory. No
  deployment is needed. To copy a game there as the tool, from your
  computer:

  ```
  rsync --rsync-path="become sortable rsync" 2026-12-25.json login.toolforge.org:/data/project/sortable/games/
  ```

## Format

| Key | Required | Description |
| --- | --- | --- |
| `title` | yes | The question, for example "Sort these Wikipedias by their number of administrators". |
| `note` | no | A short note below the title, in smaller italic text. Use it to explain something in the title, for example "Administrators are users who can delete pages and block users." |
| `submitted_by` | no | The Wikimedia username of the person who submitted the game, for example "Samwalton9". The page shows "Submitted by" and the username, with a link to the user page on Meta-Wiki. |
| `top_label` | yes | The label above the list, for example "Most admins", "Largest" or "Oldest". |
| `bottom_label` | yes | The label below the list, for example "Fewest admins", "Smallest" or "Newest". |
| `order` | no | `descending` (default): the item with the highest value goes at the top. `ascending`: the item with the lowest value goes at the top. Use `ascending` for things like "Earliest first". |
| `unit` | no | Shown after each value when the game is solved, for example "admins". |
| `as_of` | no | The date of the values, in `YYYY-MM-DD` format. When the game is solved, the page shows "Statistics as of" this date. |
| `items` | yes | Exactly 6 items. The order in the file does not matter. |

Each item has these keys:

| Key | Required | Description |
| --- | --- | --- |
| `label` | yes | The text that players sort. Each label must be different. |
| `value` | yes | A number. Each value must be different, because a tie has no single correct order. |
| `display` | no | The text shown for the value after the game is solved. Default: the value with thousands separators. Use it for dates, for example `"value": 20010115, "display": "15 January 2001"`. |
| `url` | no | A link on the label after the game is solved. |

## Check your files

Locally:

```
flask --app app check-games
```

On Toolforge, as the tool:

```
toolforge jobs run --wait --image tool-sortable/web:latest --mount=all --command "flask --app app check-games" check-games
toolforge jobs logs check-games
```

To preview a game locally, run the app in debug mode and open
`http://127.0.0.1:5000/?date=2026-12-25`. In production, the `date` parameter
works only for today and past dates.
