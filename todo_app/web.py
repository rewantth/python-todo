"""Flask web interface."""

import os
import secrets
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

from .db import DUE_VIEWS, PRIORITIES, SORT_ORDERS, Store, TodoError

FILTERS = ("q", "tag", "priority", "due", "sort")


def create_app(db_path=None, secret_key=None):
    app = Flask(__name__)
    app.config.update(
        # Without TODO_SECRET_KEY everyone is logged out when the server restarts.
        SECRET_KEY=secret_key or os.environ.get("TODO_SECRET_KEY") or secrets.token_bytes(32),
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    store = Store(db_path)

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method != "POST":
            return
        expected = session.get("csrf_token", "")
        sent = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
            abort(400, "This form has expired. Go back, reload the page and try again.")

    @app.after_request
    def security_headers(response):
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            g.user_id = session.get("user_id")
            if g.user_id is None:
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    def current_filters():
        return {name: request.args[name] for name in FILTERS if request.args.get(name)}

    def back_to_list(found=True):
        if not found:
            flash("To-do not found.")
        # Stay on the same filtered view after changing something.
        return redirect(url_for("index", **current_filters()))

    def details():
        return {
            "text": request.form.get("todoitem", ""),
            "due": request.form.get("due", ""),
            "priority": request.form.get("priority", "normal"),
            "tags": request.form.get("tags", ""),
        }

    @app.get("/")
    @login_required
    def index():
        filters = current_filters()
        try:
            todos = store.list(
                g.user_id,
                search=filters.get("q"),
                tags=filters.get("tag", ""),
                priority=filters.get("priority"),
                due=filters.get("due"),
                sort=filters.get("sort", "id"),
            )
        except TodoError as error:
            flash(str(error))
            filters = {}
            todos = store.list(g.user_id)
        return render_template(
            "index.html",
            incomplete=[todo for todo in todos if not todo.complete],
            complete=[todo for todo in todos if todo.complete],
            filters=filters,
            priorities=PRIORITIES,
            due_views=DUE_VIEWS,
            sort_orders=SORT_ORDERS,
        )

    @app.post("/add")
    @login_required
    def add():
        try:
            store.add(g.user_id, **details())
        except TodoError as error:
            flash(str(error))
        return back_to_list()

    @app.post("/complete/<int:todo_id>")
    @login_required
    def complete(todo_id):
        return back_to_list(store.set_complete(g.user_id, todo_id))

    @app.post("/delete/<int:todo_id>")
    @login_required
    def delete(todo_id):
        return back_to_list(store.remove(g.user_id, todo_id))

    @app.post("/clear")
    @login_required
    def clear():
        store.clear(g.user_id)
        return back_to_list()

    @app.route("/edit/<int:todo_id>", methods=["GET", "POST"])
    @login_required
    def edit(todo_id):
        todo = store.get(g.user_id, todo_id)
        if todo is None:
            return back_to_list(found=False)
        if request.method == "POST":
            try:
                store.update(g.user_id, todo_id, **details())
            except TodoError as error:
                flash(str(error))
            else:
                flash("To-do updated.")
                return back_to_list()
        return render_template("edit.html", todo=todo, priorities=PRIORITIES)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            try:
                store.create_user(
                    request.form.get("username", ""), request.form.get("password", "")
                )
            except TodoError as error:
                flash(str(error))
            else:
                flash("Registration successful. Please log in.")
                return redirect(url_for("login"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user_id = store.authenticate(
                request.form.get("username", ""), request.form.get("password", "")
            )
            if user_id is not None:
                session.clear()
                session["user_id"] = user_id
                flash("Login successful.")
                return redirect(url_for("index"))
            flash("Invalid username or password.")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        flash("You have been logged out.")
        return redirect(url_for("login"))

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(500)
    def error_page(error):
        return render_template("error.html", error=error), error.code

    return app
