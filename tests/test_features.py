"""Due dates, priorities, tags, search, filters and sorting."""

import re
import sqlite3
from datetime import date, timedelta

import pytest

from todo_app.cli import main
from todo_app.db import KEEP, Store, ValidationError, clean_tags, parse_due
from todo_app.web import create_app

TODAY = date(2030, 3, 15)


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("today", TODAY),
        ("Tomorrow", date(2030, 3, 16)),
        ("+3d", date(2030, 3, 18)),
        ("+2w", date(2030, 3, 29)),
        ("2031-01-02", date(2031, 1, 2)),
        ("none", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_due(typed, expected):
    assert parse_due(typed, today=TODAY) == expected


@pytest.mark.parametrize(
    "typed", ["soon", "2030-02-30", "20300101", "+d", "-1d", "+99999d", "3/4/2030"]
)
def test_parse_due_rejects_nonsense(typed):
    with pytest.raises(ValidationError):
        parse_due(typed, today=TODAY)


def test_tags_are_normalised():
    assert clean_tags(["#Home, work", "home", "  "]) == ("home", "work")


@pytest.mark.parametrize("tags", [["no/slash"], ["x" * 31], [f"t{n}" for n in range(11)]])
def test_bad_tags_are_rejected(tags):
    with pytest.raises(ValidationError):
        clean_tags(tags)


@pytest.fixture
def filled(store):
    store.add(None, "Pay rent", due="2030-03-14", priority="high", tags="home money")
    store.add(None, "Call the bank", due="2030-03-15", tags="money")
    store.add(None, "Water plants", due="2030-03-20", priority="low", tags="home")
    store.add(None, "Read a book")
    store.add(None, "Book flights", due="2030-04-30", priority="high", tags="travel")
    return store


def ids(store, **filters):
    return [todo.id for todo in store.list(None, today=TODAY, **filters)]


@pytest.mark.parametrize(
    "filters, expected",
    [
        ({}, [1, 2, 3, 4, 5]),
        ({"search": "BOOK"}, [4, 5]),
        ({"search": "mon"}, [1, 2]),
        ({"tags": ["home"]}, [1, 3]),
        ({"tags": ["home", "money"]}, [1]),
        ({"priority": "high"}, [1, 5]),
        ({"priority": "normal"}, [2, 4]),
        ({"due": "overdue"}, [1]),
        ({"due": "today"}, [1, 2]),
        ({"due": "week"}, [1, 2, 3]),
        ({"sort": "due"}, [1, 2, 3, 5, 4]),
        ({"sort": "priority"}, [1, 5, 2, 4, 3]),
        ({"tags": ["home"], "sort": "priority", "due": "week"}, [1, 3]),
    ],
)
def test_filtering_and_sorting(filled, filters, expected):
    assert ids(filled, **filters) == expected


def test_finished_items_are_not_due(filled):
    filled.set_complete(None, 1)
    assert ids(filled, due="today") == [2]
    assert not filled.get(None, 1).is_overdue(TODAY)


@pytest.mark.parametrize("filters", [{"due": "never"}, {"sort": "text"}, {"priority": "urgent"}])
def test_unknown_filters_are_rejected(store, filters):
    with pytest.raises(ValidationError):
        store.list(None, **filters)


def test_update_changes_only_what_is_given(filled):
    filled.update(None, 1, priority="low")
    todo = filled.get(None, 1)
    assert (todo.text, todo.due, todo.priority, todo.tags) == (
        "Pay rent",
        date(2030, 3, 14),
        "low",
        ("home", "money"),
    )
    filled.update(None, 1, due=None, tags=[])
    todo = filled.get(None, 1)
    assert (todo.due, todo.tags) == (None, ())
    with pytest.raises(ValidationError):
        filled.update(None, 1, due=KEEP)


def test_old_rows_get_defaults(tmp_path):
    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    with connection:
        connection.execute(
            "CREATE TABLE Todo (id INTEGER PRIMARY KEY, text TEXT, complete BOOLEAN, "
            "user_id INTEGER)"
        )
        connection.execute("INSERT INTO Todo VALUES (1, 'old item', 0, NULL)")
    connection.close()

    todo = Store(path).get(None, 1)

    assert (todo.text, todo.due, todo.priority, todo.tags) == ("old item", None, "normal", ())
    assert Store(path).get(None, 1) == todo  # opening again does not upgrade again


def test_command_line(capsys):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    main(["add", "pay", "rent", "-d", yesterday, "-p", "high", "-t", "home", "-t", "money"])
    main(["add", "buy milk", "--due", "today", "--tag", "errand"])
    main(["add", "someday"])
    capsys.readouterr()

    main(["list", "--sort", "priority"])
    assert capsys.readouterr().out.splitlines() == [
        f"   1 [ ] pay rent  !high  due {yesterday} (overdue)  #home  #money",
        f"   2 [ ] buy milk  due {date.today().isoformat()} (today)  #errand",
        "   3 [ ] someday",
    ]

    main(["list", "--due", "overdue"])
    assert "pay rent" in capsys.readouterr().out
    main(["list", "--search", "milk", "--tag", "errand"])
    assert capsys.readouterr().out.startswith("   2 ")

    assert main(["edit", "1", "--due", "none", "--untag", "money", "--tag", "flat"]) == 0
    capsys.readouterr()
    main(["list", "--tag", "flat"])
    assert capsys.readouterr().out == "   1 [ ] pay rent  !high  #flat  #home\n"


@pytest.mark.parametrize(
    "arguments, message",
    [
        (["add", "x", "--due", "someday"], "is not a date"),
        (["add", "x", "--tag", "a/b"], "is not a tag"),
        (["edit", "1"], "Nothing to change"),
        (["edit", "9", "--priority", "low"], "no item with id 9"),
    ],
)
def test_command_line_errors(capsys, arguments, message):
    main(["add", "first"])
    assert main(arguments) == 1
    assert message in capsys.readouterr().err


@pytest.fixture
def client():
    app = create_app(secret_key="test")
    app.testing = True
    client = app.test_client()
    post(client, "/register", username="alice", password="password-123")
    post(client, "/login", username="alice", password="password-123")
    return client


def post(client, path, **data):
    with client.session_transaction() as session:
        signed_in = "user_id" in session
    page = client.get("/" if signed_in else "/login").get_data(as_text=True)
    data["csrf_token"] = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    return client.post(path, data=data, follow_redirects=True)


def listed(client, query=""):
    """The text of the two lists, without the forms above them."""
    page = client.get("/" + query).get_data(as_text=True)
    return page.split("<h2>Incomplete</h2>")[1]


def test_web_details_search_and_filters(client):
    post(client, "/add", todoitem="Pay rent", due="2000-01-01", priority="high", tags="home")
    post(client, "/add", todoitem="Read a book", due="", priority="low", tags="fun")

    everything = listed(client)
    assert "due 2000-01-01 (overdue)" in everything
    assert "high priority" in everything and "#home" in everything

    for query in ("?q=rent", "?tag=home", "?priority=high", "?due=overdue"):
        shown = listed(client, query)
        assert "Pay rent" in shown and "Read a book" not in shown, query

    by_priority = listed(client, "?sort=priority")
    assert by_priority.index("Pay rent") < by_priority.index("Read a book")


def test_web_edit_details(client):
    post(client, "/add", todoitem="Draft", tags="work")
    post(client, "/edit/1", todoitem="Final", due="2031-05-06", priority="high", tags="done-soon")
    shown = listed(client)
    for expected in ("Final", "due 2031-05-06", "high priority", "#done-soon"):
        assert expected in shown
    assert "#work" not in shown


def test_web_keeps_the_filtered_view_after_an_action(client):
    post(client, "/add", todoitem="Pay rent", tags="home")
    assert 'action="/complete/1?tag=home&amp;sort=due"' in listed(client, "?tag=home&sort=due")
    response = post(client, "/complete/1?tag=home&sort=due")
    assert response.request.args.to_dict() == {"tag": "home", "sort": "due"}


def test_web_reports_bad_input(client):
    response = post(client, "/add", todoitem="x", due="not-a-date")
    assert "is not a date" in response.get_data(as_text=True)
    page = client.get("/?sort=nonsense").get_data(as_text=True)
    assert "Sort by id, due or priority." in page
