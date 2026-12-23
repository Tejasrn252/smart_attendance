"""Single-process production entry point. Terminate HTTPS at the local proxy."""
import os

os.environ["APP_ENV"] = "production"

from app import app, initialize_database
from waitress import serve


if __name__ == "__main__":
    initialize_database()
    serve(app, host="127.0.0.1", port=5000, threads=8, max_request_body_size=32768)
