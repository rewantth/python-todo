"""Run the web app with `python app.py`, or point a WSGI server at `app:app`."""

from todo_app.web import create_app

app = create_app()

if __name__ == "__main__":
    app.run(port=5002)
