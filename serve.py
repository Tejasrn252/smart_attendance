"""Use behind an HTTPS proxy. The on-device server only listens on loopback."""
import os

os.environ["APP_ENV"] = "production"

from app import Admin, app, initialize_database
from waitress import serve


def start(host="127.0.0.1", port=5000):
    initialize_database()
    with app.app_context():
        if not Admin.query.first() and len(app.config["SETUP_CODE"]) < 32:
            raise RuntimeError("Provision an administrator or supply a private SETUP_CODE of at least 32 characters.")
    serve(app, host=host, port=port, threads=6, max_request_body_size=256 * 1024)


if __name__ == "__main__":
    start()
