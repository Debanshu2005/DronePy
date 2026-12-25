from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from dronepy.flight.cli import run_simulator
from dronepy.flight.flight_manager import FlightSettings
from dronepy.flight.preview import PREVIEW_WARNING, write_web_preview
from tests.test_flight_stage1 import FIXTURE, MockAdapter


class FlightPreviewTests(unittest.TestCase):
    def test_cli_and_web_show_the_same_original_request_and_plan(self):
        instruction = "Please Take Off to 6 m."
        adapter = MockAdapter()
        adapter.now = monotonic()
        adapter.refresh()
        adapter.close = Mock()
        preview_written = Event()

        def quit_after_preview(_prompt):
            preview_written.wait(3)
            return "quit"

        def save_preview(directory, original, steps):
            path = write_web_preview(directory, original, steps)
            preview_written.set()
            return path

        output = StringIO()
        with TemporaryDirectory() as directory:
            with (patch("builtins.input", side_effect=quit_after_preview),
                  patch("dronepy.flight.cli.write_web_preview", side_effect=save_preview),
                  redirect_stdout(output)):
                run_simulator(adapter, FlightSettings.load(FIXTURE), instruction, web_preview_dir=directory)
            self.assertTrue(preview_written.is_set(), output.getvalue())
            [preview] = Path(directory).glob("flight-preview-*.html")
            html = preview.read_text(encoding="utf-8")
        steps = "1. Take off to 6 metres above home."
        original = f"Original request: {instruction}"
        self.assertIn(f"{PREVIEW_WARNING}\n{original}\n{steps}", output.getvalue())
        self.assertIn(f"<pre>{original}</pre>\n  <pre>{steps}", html)
        self.assertIn(PREVIEW_WARNING, html)
        self.assertEqual(adapter.commands, [])

    def test_web_preview_renders_input_as_text(self):
        with TemporaryDirectory() as directory:
            path = write_web_preview(directory, "<script>alert(1)</script>", "Fly to <east & west>.")
            html = path.read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("&lt;east &amp; west&gt;", html)
        self.assertNotIn("<script>", html)
