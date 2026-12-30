"""Load settings from environment variables (.env).

Author: Faisal Ahmed
"""

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """A setting is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    # repr=False keeps the token out of logs if the object is ever printed.
    token: str = field(repr=False)
    whitelisted_admins: frozenset[int]
    scrape_url: str = "https://books.toscrape.com/"
    scrape_pages: int = 10
    scrape_delay: float = 1.5
    inbox_dir: Path = PROJECT_DIR / "inbox"
    data_dir: Path = PROJECT_DIR / "runtime"

    @property
    def audit_log(self):
        return self.data_dir / "logs" / "security_audit.log"


def load_settings(env_file=PROJECT_DIR / ".env"):
    # Variables already set in the terminal take priority over the .env file.
    load_dotenv(env_file)

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    admins = os.environ.get("WHITELISTED_ADMINS", "").strip()

    missing = [
        name
        for name, value in [("TELEGRAM_BOT_TOKEN", token), ("WHITELISTED_ADMINS", admins)]
        if not value
    ]
    if missing:
        raise ConfigError(f"Missing environment variables: {', '.join(missing)}")

    try:
        admin_ids = frozenset(int(part) for part in admins.split(",") if part.strip())
    except ValueError:
        raise ConfigError(
            "WHITELISTED_ADMINS must be numeric Telegram user IDs separated by commas"
        ) from None
    if not admin_ids:
        raise ConfigError("WHITELISTED_ADMINS does not contain any user ID")

    try:
        pages = int(os.environ.get("SCRAPE_PAGES") or 10)
        delay = float(os.environ.get("SCRAPE_DELAY") or 1.5)
    except ValueError:
        raise ConfigError("SCRAPE_PAGES and SCRAPE_DELAY must be numbers") from None
    if pages < 1 or delay < 0:
        raise ConfigError("SCRAPE_PAGES must be at least 1 and SCRAPE_DELAY cannot be negative")

    return Settings(
        token=token, whitelisted_admins=admin_ids, scrape_pages=pages, scrape_delay=delay
    )


class RedactingFormatter(logging.Formatter):
    """Remove the bot token from every log line, including tracebacks."""

    def __init__(self, fmt, secret):
        super().__init__(fmt)
        self.secret = secret

    def format(self, record):
        return super().format(record).replace(self.secret, "[token hidden]")


def configure_logging(secret):
    handler = logging.StreamHandler()
    handler.setFormatter(
        RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s", secret)
    )
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # httpx logs every request URL, and Telegram URLs contain the token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
