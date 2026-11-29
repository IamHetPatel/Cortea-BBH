"""engine.secure: AIKIDO_* settings from .env, and a clear refusal when Zen is not installed."""
import io
import os
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from engine import secure


class LoadEnvTest(unittest.TestCase):
    def test_copies_only_aikido_settings_and_keeps_existing_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = pathlib.Path(tmp) / ".env"
            env.write_text("GEMINI_API_KEY=g\nAIKIDO_TOKEN='AIK_RUNTIME_x'\nAIKIDO_BLOCK=true\nAIKIDO_DEBUG=\n")
            with mock.patch.dict(os.environ, {"AIKIDO_BLOCK": "false"}, clear=True):
                self.assertEqual(secure.load_aikido_env(env), ["AIKIDO_TOKEN"])
                self.assertEqual(os.environ["AIKIDO_TOKEN"], "AIK_RUNTIME_x")
                self.assertEqual(os.environ["AIKIDO_BLOCK"], "false")      # environment wins over .env
                self.assertNotIn("GEMINI_API_KEY", os.environ)            # other secrets are not touched
                self.assertNotIn("AIKIDO_DEBUG", os.environ)              # empty values are skipped

    def test_missing_env_file_is_fine(self) -> None:
        self.assertEqual(secure.load_aikido_env(pathlib.Path("/nonexistent/.env")), [])


class MissingZenTest(unittest.TestCase):
    def test_main_refuses_with_install_hint_when_aikido_zen_is_absent(self) -> None:
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"aikido_zen": None}), redirect_stderr(err):
            self.assertEqual(secure.main(["practice"]), 1)
        self.assertIn("pip install", err.getvalue())


if __name__ == "__main__":
    unittest.main()
