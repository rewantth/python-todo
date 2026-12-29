import pytest

from todo_app.db import Store


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch, tmp_path):
    """Keep the tests away from the real database and settings."""
    for name in ("TODO_USER", "TODO_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TODO_DB", str(tmp_path / "todo.db"))


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "todo.db")
