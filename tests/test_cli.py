import os
import subprocess
import sys
from pathlib import Path

import pytest

from todo_app.cli import main
from todo_app.db import Store


@pytest.fixture
def run(capsys):
    def run_command(*args):
        status = main(list(args))
        captured = capsys.readouterr()
        return status, captured.out, captured.err

    return run_command


def test_add_list_done_remove(run):
    assert run("add", "buy", "oat", "milk") == (0, "Added 1\n", "")
    run("add", "walk the dog")
    assert run("done", "1") == (0, "Finished 1\n", "")

    assert run("list")[1] == "   1 [x] buy oat milk\n   2 [ ] walk the dog\n"
    assert run("list", "--pending")[1] == "   2 [ ] walk the dog\n"
    assert run("list", "--done")[1] == "   1 [x] buy oat milk\n"

    assert run("rm", "1", "2") == (0, "Removed 1\nRemoved 2\n", "")
    assert run("list")[1] == "No items.\n"


def test_edit(run):
    run("add", "tpyo")
    assert run("edit", "1", "typo", "fixed")[0] == 0
    assert "typo fixed" in run("list")[1]
    assert run("edit", "9", "nothing")[0] == 1


def test_missing_ids_are_reported_and_the_rest_still_run(run):
    run("add", "one")
    status, out, err = run("done", "1", "42")
    assert status == 1
    assert out == "Finished 1\n"
    assert "no item with id 42" in err


@pytest.mark.parametrize("bad", ["abc", "0", "-3", "1.5", str(2**63)])
def test_invalid_id_is_a_usage_error(run, bad):
    with pytest.raises(SystemExit) as stopped:
        run("done", "--", bad)
    assert stopped.value.code == 2


def test_empty_text_is_an_error(run):
    status, _, err = run("add", "   ")
    assert status == 1
    assert "cannot be empty" in err


def test_clear(run):
    run("add", "a")
    run("add", "b")
    run("done", "1")
    assert run("clear")[1] == "Removed 1 item\n"
    assert run("clear", "--all", "--yes")[1] == "Removed 1 item\n"


@pytest.mark.parametrize("answer, remaining", [("n", 1), ("", 1), ("y", 0)])
def test_clear_all_asks_first(run, monkeypatch, answer, remaining):
    run("add", "a")
    monkeypatch.setattr("builtins.input", lambda _: answer)
    run("clear", "--all")
    assert len(Store().list(None)) == remaining


def test_clear_all_without_a_terminal_deletes_nothing(run, monkeypatch):
    def closed_input(_):
        raise EOFError

    run("add", "a")
    monkeypatch.setattr("builtins.input", closed_input)
    assert run("clear", "--all")[0] == 1
    assert len(Store().list(None)) == 1


def test_user_option_works_on_that_account(run):
    alice = Store().create_user("alice", "password-a")
    run("--user", "alice", "add", "from the terminal")
    assert [todo.text for todo in Store().list(alice)] == ["from the terminal"]
    assert run("list")[1] == "No items.\n"


def test_unknown_user(run):
    status, _, err = run("--user", "ghost", "list")
    assert status == 1
    assert "no user named 'ghost'" in err


def test_db_option(run, tmp_path):
    other = str(tmp_path / "other.db")
    run("--db", other, "add", "elsewhere")
    assert "elsewhere" in run("--db", other, "list")[1]
    assert run("list")[1] == "No items.\n"


def test_unreadable_database_gives_a_message_not_a_traceback(run, tmp_path):
    broken = tmp_path / "broken.db"
    broken.write_text("this is not a database" * 100)
    status, _, err = run("--db", str(broken), "list")
    assert status == 1
    assert "todo: error:" in err


def test_debugger_is_refused_on_a_public_address(run):
    status, _, err = run("serve", "--debug", "--host", "0.0.0.0")
    assert status == 1
    assert "--debug" in err


def test_runs_as_a_module_on_a_console_without_unicode(tmp_path):
    Store().add(None, "caf\u00e9 \U0001f600")
    result = subprocess.run(
        [sys.executable, "-m", "todo_app", "list"],
        capture_output=True,
        cwd=Path(__file__).parents[1],
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
    )
    assert result.returncode == 0, result.stderr
    assert b"caf? ?" in result.stdout
