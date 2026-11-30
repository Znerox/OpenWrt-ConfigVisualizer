"""Renders nwdiag-syntax text into a PNG image by invoking the nwdiag CLI."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

# Wrapper around the nwdiag CLI that makes blockdiag work with current Pillow/setuptools
NWDIAG_SCRIPT = str(Path(__file__).with_name("nwdiag_compat.py"))

DEFAULT_FONT_PATH = os.environ.get(
    "NWDIAG_FONT_PATH", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
)


class RenderError(RuntimeError):
    """Raised when the nwdiag CLI fails to produce an image."""


def render_png(diag_text: str, *, font_path: str = DEFAULT_FONT_PATH, timeout: float = 20.0) -> bytes:
    """Render nwdiag-syntax text to a PNG image, returning the raw image bytes.

    Runs `nwdiag` in a subprocess against files in a private temporary
    directory, so concurrent calls never share or collide on filenames.
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        diag_path = Path(tmp_dir) / "diagram.diag"
        png_path = Path(tmp_dir) / "diagram.png"
        diag_path.write_text(diag_text, encoding="utf-8")

        # --no-transparency gives a white background instead of a see-through one
        command = [
            sys.executable, NWDIAG_SCRIPT, "-T", "PNG", "--no-transparency",
            "-o", str(png_path), str(diag_path),
        ]
        # Without a font, nwdiag falls back to Pillow's built-in one, which only
        # covers basic Latin text -- so a missing font degrades instead of failing
        if os.path.exists(font_path):
            command[2:2] = ["-f", font_path]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RenderError("Diagram rendering timed out") from exc

        if result.returncode != 0 or not png_path.exists():
            message = result.stderr.strip() or result.stdout.strip() or "unknown nwdiag failure"
            raise RenderError(f"nwdiag failed: {message}")

        return png_path.read_bytes()
