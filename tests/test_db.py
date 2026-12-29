import sqlite3

import pytest

from todo_app.db import (
    MAX_ID,
    MAX_TEXT_LENGTH,
    Store,
    UserExists,
    ValidationError,
    default_db_path,
)


def texts(store, owner=None, complete=None):
    return [todo.text for todo in store.list(owner, complete)]


def test_items_survive_reopening(store):
    store.add(None, "  buy milk  ")
    assert texts(Store(store.path)) == ["buy milk"]


def test_complete_edit_and_remove(store):
    first = store.add(None, "one")
    second = store.add(None, "two")
    assert store.set_complete(None, first)
    assert texts(store, complete=True) == ["one"]
    assert texts(store, complete=False) == ["two"]
    assert store.update(None, second, "TWO")
    assert store.get(None, second).text == "TWO"
    assert store.remove(None, second)
    assert store.get(None, second) is None


def test_clear_removes_only_finished_items_unless_told_otherwise(store):
    store.set_complete(None, store.add(None, "done"))
    store.add(None, "open")
    assert store.clear(None) == 1
    assert texts(store) == ["open"]
    assert store.clear(None, everything=True) == 1
    assert texts(store) == []


@pytest.mark.parametrize("bad", ["", "   ", "a\nb", "\x1b[31mred", "x" * (MAX_TEXT_LENGTH + 1)])
def test_bad_text_is_rejected(store, bad):
    with pytest.raises(ValidationError):
        store.add(None, bad)
    assert texts(store) == []


def test_emoji_and_longest_text_are_accepted(store):
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # joined with zero width joiners
    store.add(None, family)
    store.add(None, "x" * MAX_TEXT_LENGTH)
    assert texts(store)[0] == family


@pytest.mark.parametrize("todo_id", [0, -1, 999, MAX_ID + 1])
def test_unknown_ids_change_nothing(store, todo_id):
    assert store.get(None, todo_id) is None
    assert not store.set_complete(None, todo_id)
    assert not store.update(None, todo_id, "text")
    assert not store.remove(None, todo_id)


def test_one_user_cannot_touch_another_users_items(store):
    alice = store.create_user("alice", "password-a")
    bob = store.create_user("bob", "password-b")
    item = store.add(alice, "secret")

    for other in (bob, None):
        assert store.list(other) == []
        assert store.get(other, item) is None
        assert not store.set_complete(other, item)
        assert not store.update(other, item, "changed")
        assert not store.remove(other, item)
        assert store.clear(other, everything=True) == 0

    assert store.get(alice, item).text == "secret"
    assert not store.get(alice, item).complete


def test_passwords_are_hashed(store):
    user = store.create_user(" carol ", "correct horse")
    assert b"correct horse" not in store.path.read_bytes()
    assert store.authenticate("carol", "correct horse") == user
    assert store.authenticate("carol ", "correct horse") == user
    assert store.authenticate("carol", "wrong horse") is None
    assert store.authenticate("nobody", "correct horse") is None


@pytest.mark.parametrize(
    "username, password",
    [("", "long enough"), ("x" * 65, "long enough"), ("dan", "short"), ("dan", "x" * 1025)],
)
def test_bad_accounts_are_rejected(store, username, password):
    with pytest.raises(ValidationError):
        store.create_user(username, password)


def test_duplicate_username(store):
    store.create_user("erin", "password-e")
    with pytest.raises(UserExists):
        store.create_user("erin", "password-f")


def make_legacy_database(path):
    """The layout and plain text passwords that version 1 wrote."""
    connection = sqlite3.connect(path)
    with connection:
        connection.execute(
            "CREATE TABLE Users (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT)"
        )
        connection.execute(
            "CREATE TABLE Todo (id INTEGER PRIMARY KEY, text TEXT, complete BOOLEAN DEFAULT 0, "
            "user_id INTEGER, FOREIGN KEY (user_id) REFERENCES Users (id))"
        )
        connection.execute("INSERT INTO Users VALUES (1, 'old', 'plain-text-secret')")
        connection.execute("INSERT INTO Todo VALUES (1, 'kept', 1, 1)")
        connection.execute("INSERT INTO Todo VALUES (2, 'no owner', 0, NULL)")
    connection.close()


def test_old_database_is_upgraded_in_place(tmp_path):
    path = tmp_path / "old.db"
    make_legacy_database(path)

    store = Store(path)

    assert b"plain-text-secret" not in path.read_bytes()
    assert store.authenticate("old", "plain-text-secret") == 1
    assert texts(store, 1, complete=True) == ["kept"]
    assert texts(store) == ["no owner"]


def test_passwords_are_not_hashed_twice(tmp_path):
    path = tmp_path / "old.db"
    make_legacy_database(path)
    Store(path)
    assert Store(path).authenticate("old", "plain-text-secret") == 1


def test_database_location(monkeypatch, tmp_path):
    assert default_db_path() == tmp_path / "todo.db"
    monkeypatch.delenv("TODO_DB")
    assert default_db_path().parts[-2:] == (".python-todo", "todo.db")


def test_missing_folders_are_created(tmp_path):
    Store(tmp_path / "a" / "b" / "todo.db").add(None, "x")
