"""Tests for application logging and secret redaction."""

import tempfile
import unittest

from pathlib import Path

from app_logging import setup_logging, get_logger


class ApplicationLoggingTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = setup_logging(self.folder.name)
        self.logger = get_logger("test")
        self.log_dir = Path(self.folder.name) / "logs"
        self.log_file = self.log_dir / "infrawatch.log"

    def tearDown(self):
        for handler in list(self.root.handlers):
            self.root.removeHandler(handler)
            handler.close()

        self.folder.cleanup()

    def read_logs(self):
        return self.log_file.read_text(encoding="utf-8")

    def test_log_file_created(self):
        self.logger.info("Application started")

        self.assertTrue(self.log_file.is_file())
        self.assertIn("Application started", self.read_logs())

    def test_logging_levels(self):
        self.logger.info("Information")
        self.logger.warning("Warning")
        self.logger.error("Error")
        self.logger.critical("Critical")

        content = self.read_logs()

        for level in ("INFO", "WARNING", "ERROR", "CRITICAL"):
            self.assertIn(level, content)

    def test_secret_redaction(self):
        self.logger.info(
            "password=Secret123 token=PrivateToken "
            "api_key=PrivateKey"
        )

        content = self.read_logs()

        for secret in (
            "Secret123", "PrivateToken", "PrivateKey"
        ):
            self.assertNotIn(secret, content)

        self.assertIn("[REDACTED]", content)

    def test_exception_logging(self):
        try:
            raise ValueError("Confidential error message")
        except ValueError:
            self.logger.exception("Operation failed")

        content = self.read_logs()

        self.assertIn("Traceback", content)
        self.assertIn("ValueError", content)
        self.assertNotIn(
            "Confidential error message", content
        )

    def test_no_duplicate_handlers(self):
        setup_logging(self.folder.name)
        setup_logging(self.folder.name)

        self.logger.info("Unique log entry")

        self.assertEqual(len(self.root.handlers), 1)
        self.assertEqual(
            self.read_logs().count("Unique log entry"), 1
        )

    def test_log_rotation(self):
        setup_logging(
            self.folder.name,
            max_bytes=256,
            backup_count=2
        )

        for _ in range(50):
            self.logger.info("Rotation test " * 10)

        self.assertTrue(
            (self.log_dir / "infrawatch.log.1").exists()
        )

        self.assertLessEqual(
            len(list(self.log_dir.glob("infrawatch.log.*"))),
            2
        )


if __name__ == "__main__":
    unittest.main()
