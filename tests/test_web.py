import re

import pytest

from todo_app.web import create_app


@pytest.fixture
def app():
    app = create_app(secret_key="test")
    app.testing = True
    return app


def token(client, path="/login"):
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def post(client, path, **data):
    data["csrf_token"] = token(client, "/") if _logged_in(client) else token(client)
    return client.post(path, data=data, follow_redirects=True)


def _logged_in(client):
    with client.session_transaction() as session:
        return "user_id" in session


def signed_in(app, name):
    client = app.test_client()
    post(client, "/register", username=name, password="password-123")
    response = post(client, "/login", username=name, password="password-123")
    assert "Login successful." in response.get_data(as_text=True)
    return client


def page(client):
    return client.get("/").get_data(as_text=True)


def test_list_requires_login(app):
    response = app.test_client().get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_add_edit_complete_clear(app):
    client = signed_in(app, "alice")
    post(client, "/add", todoitem="write tests")
    assert "write tests" in page(client)

    post(client, "/edit/1", todoitem="write more tests")
    assert "write more tests" in page(client)

    post(client, "/complete/1")
    assert "<s>write more tests</s>" in page(client)

    post(client, "/clear")
    assert "write more tests" not in page(client)


def test_delete(app):
    client = signed_in(app, "alice")
    post(client, "/add", todoitem="temporary")
    post(client, "/delete/1")
    assert "temporary" not in page(client)


def test_error_messages_are_shown(app):
    client = app.test_client()
    bad_login = post(client, "/login", username="nobody", password="password-123")
    assert "Invalid username or password." in bad_login.get_data(as_text=True)

    short = post(client, "/register", username="bob", password="short")
    assert "at least 8 characters" in short.get_data(as_text=True)

    post(client, "/register", username="bob", password="password-123")
    again = post(client, "/register", username="bob", password="password-123")
    assert "That username is taken." in again.get_data(as_text=True)


def test_empty_item_is_rejected(app):
    client = signed_in(app, "alice")
    response = post(client, "/add", todoitem="   ")
    assert "cannot be empty" in response.get_data(as_text=True)


def test_text_is_escaped(app):
    client = signed_in(app, "alice")
    post(client, "/add", todoitem="<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in page(client)


def test_other_users_items_are_out_of_reach(app):
    alice = signed_in(app, "alice")
    post(alice, "/add", todoitem="private")
    mallory = signed_in(app, "mallory")

    for path in ("/complete/1", "/delete/1", "/edit/1"):
        response = post(mallory, path, todoitem="changed")
        assert "To-do not found." in response.get_data(as_text=True)

    assert "private" in page(alice)
    assert "<s>private</s>" not in page(alice)


@pytest.mark.parametrize("path", ["/add", "/complete/1", "/delete/1", "/clear", "/logout"])
@pytest.mark.parametrize("sent", [{}, {"csrf_token": "wrong"}, {"csrf_token": "\u00e9"}])
def test_posts_without_the_right_token_are_refused(app, path, sent):
    client = signed_in(app, "alice")
    post(client, "/add", todoitem="stays")
    page(client)
    assert client.post(path, data=sent).status_code == 400
    assert "stays" in page(client)


@pytest.mark.parametrize("path", ["/add", "/complete/1", "/delete/1", "/clear", "/logout"])
def test_changes_cannot_be_made_with_get(app, path):
    assert signed_in(app, "alice").get(path).status_code == 405


def test_logout(app):
    client = signed_in(app, "alice")
    post(client, "/logout")
    assert client.get("/").status_code == 302


def test_unknown_page_and_security_headers(app):
    response = app.test_client().get("/nothing-here")
    assert response.status_code == 404
    assert "Not Found" in response.get_data(as_text=True)
    assert response.headers["X-Frame-Options"] == "DENY"


def test_secret_key_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("TODO_SECRET_KEY", "from-env")
    assert create_app().config["SECRET_KEY"] == "from-env"
