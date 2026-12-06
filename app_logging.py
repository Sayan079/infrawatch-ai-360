"""Centralized application logging for InfraWatch AI 360."""

import logging
import re
import traceback

from pathlib import Path
from logging.handlers import RotatingFileHandler


LOGGER_NAME = "infrawatch"
MAX_LOG_SIZE = 5 * 1024 * 1024
BACKUP_COUNT = 5


class SafeFormatter(logging.Formatter):
    """Redact common secret patterns from log messages."""

    SECRET_PATTERN = re.compile(
        r'(?i)(password|passwd|pwd|token|api[_-]?key|secret)'
        r'(\s*[:=]\s*)'
        r'("[^"]*"|\'[^\']*\'|[^\s,;]+)'
    )

    def format(self, record):
        message = super().format(record)

        message = self.SECRET_PATTERN.sub(
            r"\1\2[REDACTED]",
            message
        )

        message = re.sub(
            r"(?i)Bearer\s+[A-Za-z0-9._~-]+",
            "Bearer [REDACTED]",
            message
        )

        return message

    def formatException(self, exc_info):
        # Keep stack locations without raw exception messages
        # or source lines that could contain sensitive values.
        exc_type, _, tb = exc_info

        frames = traceback.extract_tb(tb)

        lines = ["Traceback (most recent call last):"]

        for frame in frames:
            lines.append(
                f"  {Path(frame.filename).name}:"
                f"{frame.lineno} in {frame.name}"
            )

        lines.append(exc_type.__name__)

        return "\n".join(lines)


def setup_logging(base_dir, max_bytes=MAX_LOG_SIZE,
                  backup_count=BACKUP_COUNT):

    folder = Path(base_dir) / "logs"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = SafeFormatter(
        "%(asctime)s | %(levelname)-8s | "
        "%(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    handler = RotatingFileHandler(
        folder / "infrawatch.log",
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8"
    )

    handler.setFormatter(formatter)
    logger.addHandler(handler)

    return logger


def get_logger(component):
    return logging.getLogger(
        f"{LOGGER_NAME}.{component}"
    )
