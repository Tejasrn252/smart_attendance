import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))


def session_key(production):
    key = os.environ.get("SECRET_KEY", "")
    if len(key) >= 32 and key != "smart-attendance-presentation-key-2026":
        return key
    if production:
        raise RuntimeError("Set a private, randomly generated SECRET_KEY of at least 32 characters.")
    return secrets.token_hex(32)


class Config:
    PRODUCTION = os.getenv("APP_ENV") == "production"
    BROWSER_CAMERA = os.getenv("CAMERA_MODE", "local") == "browser"
    SETUP_CODE = os.getenv("SETUP_CODE", "")
    SECRET_KEY = session_key(PRODUCTION)
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///attendance.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 32 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = PRODUCTION
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    SESSION_REFRESH_EACH_REQUEST = False
