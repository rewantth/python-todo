# python-todo

A to-do list you can use from the terminal or in a browser. Items have due dates, priorities and tags, and you can search, filter and sort them. The web app has user accounts. Both interfaces store everything in one SQLite file.

## Install

You need Python 3.10 or newer.

```
git clone https://github.com/rewantth/python-todo.git
cd python-todo
pip install .
```

This installs the `todo` command. `python -m todo_app` does the same thing.

## Command line

```
todo add Pay rent --due 2027-01-01 --priority high --tag home
todo add Call the bank -d tomorrow -t money
todo list
todo done 1
todo edit 2 --due +1w --tag urgent
todo edit 2 Call the credit union
todo remove 2
todo clear
```

| Command | What it does |
| --- | --- |
| `add TEXT` | Adds an item. Takes `--due`, `--priority` and `--tag`. |
| `list` | Shows items. See the filters below. |
| `done ID ...` | Marks items as finished. |
| `edit ID [TEXT]` | Changes the text, due date, priority or tags. `--untag` removes a tag. |
| `remove ID ...` | Deletes items. `rm` works too. |
| `clear` | Deletes finished items. `clear --all` deletes everything after asking; `-y` skips the question. |
| `serve` | Starts the web app. |

A due date can be `YYYY-MM-DD`, `today`, `tomorrow`, `+3d` (days) or `+2w` (weeks). Use `--due none` with `edit` to remove one. Priority is `low`, `normal` or `high`. Tags are up to 30 letters, numbers, `-` or `_`, and an item can have ten of them.

When you edit an item, put the new text before the options.

### Finding things

```
todo list --search rent
todo list --tag home --tag money
todo list --priority high
todo list --due today
todo list --sort due
```

`--search` looks in the text and tags and ignores case. Repeating `--tag` shows only items that have all of them. `--due today` shows unfinished items due today or earlier, `--due overdue` shows the ones past their date, and `--due week` shows everything due within seven days, including overdue items. `--sort` takes `id` (the default), `due` or `priority`. `--pending` and `--done` limit the list by status. You can combine any of these.

### Where the data lives

The database is `~/.python-todo/todo.db`. To use another file, pass `--db PATH` or set `TODO_DB`.

The command line has its own list, separate from the web accounts. To work on an account's list instead, pass `--user NAME` or set `TODO_USER`. `--db` and `--user` go before the command:

```
todo --user alice list
```

Anyone who can read the database file can read every list in it, so `--user` does not ask for a password.

## Web app

```
todo serve
```

Then open http://127.0.0.1:5002 and register an account. `python app.py` also works.

You can add, edit, finish and delete items, set due dates, priorities and tags, and use the same search, filters and sorting as the command line. Click a tag to see everything with that tag. "Today" means today on the server's clock.

`todo serve` uses Flask's development server, which is meant for your own machine. To host the app, point a WSGI server at `app:app`, put it behind HTTPS and set `TODO_SECRET_KEY` to a long random string. Without that variable a new key is made at each start, which logs everyone out. There is no limit on login attempts.

## Upgrading from the first version

The first version kept `todo.db` in the folder you ran it from. That file is no longer part of the repository, so back up your copy before you pull, because Git may delete it. Then point the app at it:

```
todo --db todo.db serve
```

The first time the new version opens an old database it hashes the stored passwords and adds the columns for due dates, priorities and tags. Accounts and items are kept, and you log in with the same password. Items that have no owner appear in the command line's list. The old version cannot log users in after this.

## Changes in 2.0

New features are due dates, priorities, tags, search, filters, sorting, the command line, and deleting and clearing items.

Fixed problems:

- Passwords were stored as plain text. They are now hashed.
- Any logged in user could mark another user's item as finished by changing the number in the address.
- Finishing an item and logging out happened on a plain link, and no form was protected against cross-site requests.
- The app ran with Flask's debugger on, which lets a visitor run code.
- Error messages such as "Invalid username or password" never appeared on the page.
- Empty items could be saved.

The code also gained tests, a CI workflow, packaging and a license.

## Development

```
pip install -e ".[dev]"
pytest
ruff check .
```

`todo_app/db.py` holds the storage, `todo_app/cli.py` the command line and `todo_app/web.py` the web app.

## License

MIT. See [LICENSE](LICENSE).
