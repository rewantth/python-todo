"""Command line interface."""

import argparse
import os
import sqlite3
import sys
from datetime import date

from . import __version__
from .db import DUE_VIEWS, KEEP, MAX_ID, PRIORITIES, SORT_ORDERS, Store, TodoError, clean_tags

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _item_id(value):
    try:
        number = int(value)
    except ValueError:
        number = 0
    if not 0 < number <= MAX_ID:
        raise argparse.ArgumentTypeError(f"{value!r} is not a valid id")
    return number


def _port(value):
    try:
        number = int(value)
    except ValueError:
        number = 0
    if not 0 < number < 65536:
        raise argparse.ArgumentTypeError(f"{value!r} is not a port from 1 to 65535")
    return number


def _add_detail_options(command):
    command.add_argument(
        "-d", "--due", metavar="WHEN", help="YYYY-MM-DD, today, tomorrow, +3d, +2w or none"
    )
    command.add_argument("-p", "--priority", choices=list(PRIORITIES), help="default: normal")
    command.add_argument(
        "-t", "--tag", action="append", default=[], metavar="NAME", help="can be repeated"
    )


def build_parser():
    parser = argparse.ArgumentParser(prog="todo", description="Manage a to-do list.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--db", metavar="PATH", help="database file (default: $TODO_DB or ~/.python-todo/todo.db)"
    )
    parser.add_argument(
        "--user",
        metavar="NAME",
        default=os.environ.get("TODO_USER"),
        help="work on a web account's list instead of the local one (default: $TODO_USER)",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    add = commands.add_parser("add", help="add an item")
    add.add_argument("text", nargs="+", help="what needs doing")
    _add_detail_options(add)

    show = commands.add_parser("list", help="show, search and sort items")
    which = show.add_mutually_exclusive_group()
    which.add_argument("--pending", action="store_true", help="only unfinished items")
    which.add_argument("--done", action="store_true", help="only finished items")
    show.add_argument("-s", "--search", metavar="TEXT", help="match text or tag, any case")
    show.add_argument(
        "-t", "--tag", action="append", default=[], metavar="NAME", help="repeat to require several"
    )
    show.add_argument("-p", "--priority", choices=list(PRIORITIES))
    show.add_argument(
        "--due",
        choices=DUE_VIEWS,
        help="unfinished items due today or earlier, overdue, or within a week",
    )
    show.add_argument("--sort", choices=SORT_ORDERS, default="id", help="default: %(default)s")

    done = commands.add_parser("done", help="mark items as finished")
    done.add_argument("ids", nargs="+", type=_item_id, metavar="id")

    edit = commands.add_parser("edit", help="change an item")
    edit.add_argument("id", type=_item_id)
    edit.add_argument("text", nargs="*", help="new text, if it should change")
    _add_detail_options(edit)
    edit.add_argument(
        "--untag", action="append", default=[], metavar="NAME", help="remove a tag"
    )

    remove = commands.add_parser("remove", aliases=["rm"], help="delete items")
    remove.add_argument("ids", nargs="+", type=_item_id, metavar="id")
    remove.set_defaults(command="remove")

    clear = commands.add_parser("clear", help="delete finished items")
    clear.add_argument("--all", action="store_true", help="delete unfinished items too")
    clear.add_argument("-y", "--yes", action="store_true", help="do not ask before --all")

    serve = commands.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1", help="default: %(default)s")
    serve.add_argument("--port", type=_port, default=5002, help="default: %(default)s")
    serve.add_argument("--debug", action="store_true", help="Flask debugger, local use only")
    return parser


def _error(message):
    print(f"todo: error: {message}", file=sys.stderr)
    return 1


def _serve(args):
    if args.debug and args.host not in LOOPBACK_HOSTS:
        # The Flask debugger runs any code that a visitor types into it.
        return _error("--debug is only allowed on a local address")
    from .web import create_app

    create_app(args.db).run(host=args.host, port=args.port, debug=args.debug)
    return 0


def _for_each(ids, action, verb):
    """Apply action to every id and report the ones that do not exist."""
    status = 0
    for todo_id in ids:
        if action(todo_id):
            print(f"{verb} {todo_id}")
        else:
            status = _error(f"no item with id {todo_id}")
    return status


def _confirm(question):
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _format(todo):
    # Older rows may hold control characters that would upset the terminal.
    text = "".join(char if char.isprintable() else " " for char in todo.text)
    parts = [f"{todo.id:>4} [{'x' if todo.complete else ' '}] {text}"]
    if todo.priority != "normal":
        parts.append(f"!{todo.priority}")
    if todo.due:
        note = ""
        if todo.is_overdue():
            note = " (overdue)"
        elif todo.due == date.today() and not todo.complete:
            note = " (today)"
        parts.append(f"due {todo.due.isoformat()}{note}")
    parts.extend(f"#{tag}" for tag in todo.tags)
    return "  ".join(parts)


def _edit(store, owner, args):
    todo = store.get(owner, args.id)
    if todo is None:
        return _error(f"no item with id {args.id}")
    tags = None
    if args.tag or args.untag:
        tags = (set(todo.tags) | set(clean_tags(args.tag))) - set(clean_tags(args.untag))
    store.update(
        owner,
        args.id,
        text=" ".join(args.text) if args.text else None,
        due=KEEP if args.due is None else args.due,
        priority=args.priority,
        tags=None if tags is None else sorted(tags),
    )
    print(f"Updated {args.id}")
    return 0


def _run(args):
    if args.command == "serve":
        return _serve(args)

    store = Store(args.db)
    owner = None
    if args.user:
        owner = store.user_id(args.user)
        if owner is None:
            return _error(f"no user named {args.user!r} (register in the web app first)")

    if args.command == "add":
        new_id = store.add(
            owner,
            " ".join(args.text),
            due=args.due,
            priority=args.priority,
            tags=args.tag,
        )
        print(f"Added {new_id}")
    elif args.command == "list":
        todos = store.list(
            owner,
            complete=True if args.done else False if args.pending else None,
            search=args.search,
            tags=args.tag,
            priority=args.priority,
            due=args.due,
            sort=args.sort,
        )
        if not todos:
            print("No items.")
        for todo in todos:
            print(_format(todo))
    elif args.command == "done":
        return _for_each(args.ids, lambda i: store.set_complete(owner, i), "Finished")
    elif args.command == "edit":
        return _edit(store, owner, args)
    elif args.command == "remove":
        return _for_each(args.ids, lambda i: store.remove(owner, i), "Removed")
    elif args.command == "clear":
        if args.all and not args.yes and not _confirm("Delete every item, finished or not?"):
            return _error("nothing deleted")
        count = store.clear(owner, everything=args.all)
        print(f"Removed {count} item{'' if count == 1 else 's'}")
    return 0


def main(argv=None):
    # A console that cannot print a character should not crash the program.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except TodoError as error:
        return _error(error)
    except (sqlite3.Error, OSError) as error:
        return _error(f"{args.command} failed: {error}")
    except KeyboardInterrupt:
        return 130
