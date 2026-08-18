"""Environment-based configuration for Web Scraper."""
import os

# Try to load .env file if python-dotenv is installed
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


class Config:
    FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
    FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
    FLASK_DEBUG = os.getenv("FLASK_DEBUG", "true").lower() in ("true", "1", "yes")

    DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "data", "scraper.db"))
    MAX_HISTORY = int(os.getenv("MAX_HISTORY", "200"))

    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

    RATE_LIMIT = os.getenv("RATE_LIMIT", "30/minute")

    # Scraping defaults
    DEFAULT_WAIT_TIME = int(os.getenv("DEFAULT_WAIT_TIME", "3"))
    REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "30"))
