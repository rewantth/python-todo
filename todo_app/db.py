"""SQLite storage shared by the command line and the web app."""

import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

MAX_TEXT_LENGTH = 500
MAX_USERNAME_LENGTH = 64
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
MAX_ID = 2**63 - 1  # largest integer SQLite can hold
MAX_TAGS = 10
MAX_TAG_LENGTH = 30
SCHEMA_VERSION = 2

PRIORITIES = {"low": 1, "normal": 2, "high": 3}
PRIORITY_NAMES = {number: name for name, number in PRIORITIES.items()}
DUE_VIEWS = ("today", "overdue", "week")
SORT_ORDERS = ("id", "due", "priority")
KEEP = object()  # "leave the due date alone", since None means "remove it"


class TodoError(Exception):
    """A problem that can be shown to the person using the app."""


class ValidationError(TodoError):
    pass


class UserExists(TodoError):
    pass


@dataclass(frozen=True)
class Todo:
    id: int
    text: str
    complete: bool
    due: date | None = None
    priority: str = "normal"
    tags: tuple = ()

    def is_overdue(self, today=None):
        return not self.complete and self.due is not None and self.due < (today or date.today())


def parse_due(value, today=None):
    """Turn what someone typed into a date. Empty or "none" means no due date."""
    if value is None or isinstance(value, date):
        return value
    word = value.strip().lower()
    if word in ("", "none"):
        return None
    today = today or date.today()
    if word == "today":
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    relative = re.fullmatch(r"\+([0-9]{1,4})([dw])", word)
    if relative:
        days = int(relative[1]) * (7 if relative[2] == "w" else 1)
        return today + timedelta(days=days)
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", word):
        try:
            return date.fromisoformat(word)
        except ValueError:
            pass
    raise ValidationError(
        f"{value!r} is not a date. Use YYYY-MM-DD, today, tomorrow, +3d or +2w."
    )


def clean_priority(priority):
    name = (priority or "normal").strip().lower()
    if name not in PRIORITIES:
        raise ValidationError("Priority must be low, normal or high.")
    return name


def clean_tags(tags):
    """Accept a string or a list of strings, separated by spaces or commas."""
    if isinstance(tags, str):
        tags = [tags]
    names = set()
    for chunk in tags or ():
        for word in re.split(r"[\s,]+", chunk):
            name = word.lstrip("#").lower()
            if not name:
                continue
            if len(name) > MAX_TAG_LENGTH or not re.fullmatch(r"[\w-]+", name):
                raise ValidationError(
                    f"{word!r} is not a tag. Use up to {MAX_TAG_LENGTH} letters, "
                    "numbers, - or _."
                )
            names.add(name)
    if len(names) > MAX_TAGS:
        raise ValidationError(f"A to-do can have at most {MAX_TAGS} tags.")
    return tuple(sorted(names))


def _to_todo(row):
    todo_id, text, complete, due, priority, tags = row
    try:
        due = date.fromisoformat(due) if due else None
    except ValueError:
        due = None
    return Todo(
        todo_id,
        text or "",
        bool(complete),
        due,
        PRIORITY_NAMES.get(priority, "normal"),
        tuple((tags or "").split()),
    )


def _sort_key(order):
    def due_then_none(todo):
        return (todo.due is None, todo.due or date.max)

    if order == "due":
        return lambda todo: (due_then_none(todo), -PRIORITIES[todo.priority], todo.id)
    if order == "priority":
        return lambda todo: (-PRIORITIES[todo.priority], due_then_none(todo), todo.id)
    return lambda todo: todo.id


def default_db_path():
    """Return TODO_DB if set, otherwise a file in the home directory."""
    configured = os.environ.get("TODO_DB")
    if configured:
        return Path(configured)
    return Path.home() / ".python-todo" / "todo.db"


def _has_control_characters(value):
    return any(unicodedata.category(char) in ("Cc", "Cs") for char in value)


def clean_text(text):
    text = (text or "").strip()
    if not text:
        raise ValidationError("A to-do cannot be empty.")
    if len(text) > MAX_TEXT_LENGTH:
        raise ValidationError(f"A to-do can be at most {MAX_TEXT_LENGTH} characters.")
    if _has_control_characters(text):
        raise ValidationError("A to-do cannot contain line breaks, tabs or control characters.")
    return text


def _clean_username(username):
    username = (username or "").strip()
    if not username:
        raise ValidationError("Username cannot be empty.")
    if len(username) > MAX_USERNAME_LENGTH:
        raise ValidationError(f"Username can be at most {MAX_USERNAME_LENGTH} characters.")
    if _has_control_characters(username):
        raise ValidationError("Username cannot contain control characters.")
    return username


def _check_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValidationError(f"Password can be at most {MAX_PASSWORD_LENGTH} characters.")


def _date_text(value):
    return value.isoformat() if value else None


SELECT_TODO = "SELECT id, text, complete, due, priority, tags FROM Todo"


class Store:
    """To-do items and users in one SQLite file.

    Every to-do method takes an owner. An integer is a web account. None is
    the local list that the command line uses by default.
    """

    def __init__(self, path=None):
        self.path = Path(path) if path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._create_schema()

    @contextmanager
    def _connect(self):
        """Open a connection, commit on success, and always close it."""
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _create_schema(self):
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS Users ("
                "id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS Todo ("
                "id INTEGER PRIMARY KEY, text TEXT, complete BOOLEAN DEFAULT 0, "
                "user_id INTEGER REFERENCES Users (id))"
            )
            version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            self._upgrade()

    def _upgrade(self):
        """Bring a database written by an older release up to date."""
        with self._connect() as connection:
            # Overwrite the old values on disk instead of leaving them in free space.
            connection.execute("PRAGMA secure_delete = ON")
            # Take the write lock first so two processes cannot upgrade at once.
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self._hash_plaintext_passwords(connection)
            if version < 2:
                for column in ("due TEXT", "priority INTEGER DEFAULT 2", "tags TEXT"):
                    connection.execute(f"ALTER TABLE Todo ADD COLUMN {column}")
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _hash_plaintext_passwords(self, connection):
        """The first release stored passwords exactly as typed."""
        rows = connection.execute(
            "SELECT id, password FROM Users WHERE password IS NOT NULL"
        ).fetchall()
        for user_id, password in rows:
            connection.execute(
                "UPDATE Users SET password = ? WHERE id = ?",
                (generate_password_hash(password), user_id),
            )

    # Users

    def create_user(self, username, password):
        username = _clean_username(username)
        _check_password(password)
        try:
            with self._connect() as connection:
                cursor = connection.execute(
                    "INSERT INTO Users (username, password) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
        except sqlite3.IntegrityError:
            raise UserExists("That username is taken.") from None
        return cursor.lastrowid

    def _find_user(self, username):
        with self._connect() as connection:
            return connection.execute(
                "SELECT id, password FROM Users WHERE username = ?", (username,)
            ).fetchone()

    def user_id(self, username):
        row = self._find_user(username)
        return row[0] if row else None

    def authenticate(self, username, password):
        """Return the user id, or None if the name or password is wrong."""
        if len(password) > MAX_PASSWORD_LENGTH:
            return None
        row = self._find_user(username) or self._find_user(username.strip())
        if row and row[1] and check_password_hash(row[1], password):
            return row[0]
        return None

    # To-do items

    def add(self, owner, text, due=None, priority="normal", tags=()):
        values = (
            clean_text(text),
            _date_text(parse_due(due)),
            PRIORITIES[clean_priority(priority)],
            " ".join(clean_tags(tags)),
            owner,
        )
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO Todo (text, complete, due, priority, tags, user_id) "
                "VALUES (?, 0, ?, ?, ?, ?)",
                values,
            )
        return cursor.lastrowid

    def list(
        self,
        owner,
        complete=None,
        search=None,
        tags=(),
        priority=None,
        due=None,
        sort="id",
        today=None,
    ):
        """Return the owner's items that match every filter given.

        search looks in the text and the tags. Every tag in tags must be present.
        due is "today" (due today or earlier), "overdue" or "week" (due within
        seven days or earlier). The last two leave out finished items.
        """
        if due and due not in DUE_VIEWS:
            raise ValidationError("The due filter must be today, overdue or week.")
        if sort not in SORT_ORDERS:
            raise ValidationError("Sort by id, due or priority.")
        wanted_tags = set(clean_tags(tags))
        priority = clean_priority(priority) if priority else None
        today = today or date.today()

        with self._connect() as connection:
            rows = connection.execute(f"{SELECT_TODO} WHERE user_id IS ?", (owner,)).fetchall()
        todos = [_to_todo(row) for row in rows]

        if complete is not None:
            todos = [todo for todo in todos if todo.complete == complete]
        if search:
            needle = search.strip().casefold()
            todos = [
                todo
                for todo in todos
                if needle in todo.text.casefold() or any(needle in tag for tag in todo.tags)
            ]
        if wanted_tags:
            todos = [todo for todo in todos if wanted_tags <= set(todo.tags)]
        if priority:
            todos = [todo for todo in todos if todo.priority == priority]
        if due:
            last = {"today": today, "overdue": today - timedelta(days=1)}.get(
                due, today + timedelta(days=7)
            )
            todos = [t for t in todos if not t.complete and t.due is not None and t.due <= last]
        return sorted(todos, key=_sort_key(sort))

    def get(self, owner, todo_id):
        if not 0 < todo_id <= MAX_ID:
            return None
        with self._connect() as connection:
            row = connection.execute(
                f"{SELECT_TODO} WHERE id = ? AND user_id IS ?", (todo_id, owner)
            ).fetchone()
        return _to_todo(row) if row else None

    def _change_one(self, query, params, todo_id, owner):
        """Run an update or delete on one item. Return False if it is not the owner's."""
        if not 0 < todo_id <= MAX_ID:
            return False
        with self._connect() as connection:
            cursor = connection.execute(
                query + " WHERE id = ? AND user_id IS ?", (*params, todo_id, owner)
            )
        return cursor.rowcount == 1

    def set_complete(self, owner, todo_id, complete=True):
        return self._change_one("UPDATE Todo SET complete = ?", (int(complete),), todo_id, owner)

    def update(self, owner, todo_id, text=None, due=KEEP, priority=None, tags=None):
        """Change the fields that are given. Return False if there is no such item."""
        changes = {}
        if text is not None:
            changes["text"] = clean_text(text)
        if due is not KEEP:
            changes["due"] = _date_text(parse_due(due))
        if priority is not None:
            changes["priority"] = PRIORITIES[clean_priority(priority)]
        if tags is not None:
            changes["tags"] = " ".join(clean_tags(tags))
        if not changes:
            raise ValidationError("Nothing to change.")
        # Column names come from the keys above, never from input.
        assignments = ", ".join(f"{column} = ?" for column in changes)
        return self._change_one(
            f"UPDATE Todo SET {assignments}", tuple(changes.values()), todo_id, owner
        )

    def remove(self, owner, todo_id):
        return self._change_one("DELETE FROM Todo", (), todo_id, owner)

    def clear(self, owner, everything=False):
        """Delete finished items, or all items. Return how many were deleted."""
        query = "DELETE FROM Todo WHERE user_id IS ?"
        if not everything:
            query += " AND complete = 1"
        with self._connect() as connection:
            return connection.execute(query, (owner,)).rowcount
