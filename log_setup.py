"""One diary (log) format for the whole app, with keys blacked out.

Every line shows the time, how serious it is, which file wrote it, and the message:
    2026-12-30 18:42:10 ERROR app: Gemini error ...

Error messages from other libraries can repeat a key back to us, so before a line is
written, every secret value we know is replaced by ***.
"""
import logging
import os
import re

SECRET_SETTINGS = ("GITHUB_TOKEN", "GEMINI_API_KEY", "WEBHOOK_SECRET", "DATABASE_URL")
FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
# The password inside an address such as postgresql://user:password@host/db
URL_PASSWORD = re.compile(r"(://[^/\s:@]+:)[^\s@]+@")


def hide_secrets(text: str) -> str:
    for name in SECRET_SETTINGS:
        value = os.getenv(name)
        if value and len(value) >= 8:  # a tiny value would black out ordinary words
            text = text.replace(value, "***")
    return URL_PASSWORD.sub(r"\1***@", text)


class SafeFormatter(logging.Formatter):
    def format(self, record):
        return hide_secrets(super().format(record))  # also covers the error details


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter(FORMAT, "%Y-%m-%d %H:%M:%S"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
