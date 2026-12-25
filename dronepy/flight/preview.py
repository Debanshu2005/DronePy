"""Render one prepared flight plan for operator review."""

from html import escape
from pathlib import Path
from unicodedata import category
from uuid import uuid4


PREVIEW_WARNING = "Only these steps will run. Check that nothing you asked for is missing."


def visible_text(text, *, ascii_only=False):
    # Show control characters visibly so untrusted text cannot rewrite the terminal.
    return "".join(char if (char.isprintable() or category(char) == "Zs") and (not ascii_only or char.isascii())
                   else ascii(char)[1:-1] for char in text)


def request_line(instruction, *, ascii_only=False):
    return f"Original request: {visible_text(instruction, ascii_only=ascii_only)}"


def write_web_preview(directory, instruction, steps):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"flight-preview-{uuid4().hex}.html"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(f"""<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DronePy flight preview</title>
<style>
  body {{ max-width: 48rem; margin: 2rem auto; padding: 0 1rem; font: 1rem/1.5 system-ui, sans-serif; }}
  pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
</style>
<main>
  <h1>DronePy flight preview</h1>
  <p>This is a snapshot. Confirm the current plan in the CLI.</p>
  <p><strong>{PREVIEW_WARNING}</strong></p>
  <pre>{escape(request_line(instruction))}</pre>
  <pre>{escape(steps)}</pre>
</main>
</html>
""")
    return path
