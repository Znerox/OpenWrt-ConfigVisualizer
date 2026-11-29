"""Run the nwdiag CLI with compatibility shims for current Pillow and setuptools.

blockdiag 3.0.0 (which nwdiag is built on, and the last release, from 2021)
still uses APIs that have since been removed:

- `pkg_resources.iter_entry_points` — `pkg_resources` is gone from setuptools 81+
- `PIL.ImageFont.FreeTypeFont.getsize`, `PIL.ImageDraw.ImageDraw.textsize` and
  `PIL.Image.ANTIALIAS` — all removed in Pillow 10
- a font size of 0, which blockdiag reaches when shrinking a label that
  doesn't fit; current Pillow rejects it

This script restores those names (built on their modern replacements), then
hands off to nwdiag's own CLI entry point. It's run as a standalone script in a
subprocess by `render.py`, so the patches only ever exist in that short-lived
process. Usage is identical to the `nwdiag` command:

    python nwdiag_compat.py -T PNG -f font.ttf -o out.png in.diag

If blockdiag/nwdiag ever ship a release that fixes this, delete this file and
call the `nwdiag` command directly again.
"""

from __future__ import annotations

import sys
import types
from importlib import metadata


def _install_pkg_resources_shim() -> None:
    try:
        import pkg_resources  # noqa: F401 -- still present (setuptools < 81); nothing to do
        return
    except ImportError:
        pass

    def iter_entry_points(group, name=None):
        for entry_point in metadata.entry_points(group=group):
            if name is None or entry_point.name == name:
                yield entry_point

    shim = types.ModuleType("pkg_resources")
    shim.iter_entry_points = iter_entry_points
    sys.modules["pkg_resources"] = shim


def _install_pillow_shims() -> None:
    from PIL import Image, ImageDraw, ImageFont

    if not hasattr(Image, "ANTIALIAS"):
        Image.ANTIALIAS = Image.Resampling.LANCZOS

    # The removed methods returned the text's (width, height) measured from the
    # drawing origin, i.e. the right/bottom edges of today's bounding box.
    if not hasattr(ImageFont.FreeTypeFont, "getsize"):
        def getsize(self, text, *args, **kwargs):
            _, _, right, bottom = self.getbbox(text, *args, **kwargs)
            return right, bottom

        ImageFont.FreeTypeFont.getsize = getsize

    if not hasattr(ImageDraw.ImageDraw, "textsize"):
        def textsize(self, text, font=None, *args, **kwargs):
            _, _, right, bottom = self.textbbox((0, 0), text, font=font, *args, **kwargs)
            return right, bottom

        ImageDraw.ImageDraw.textsize = textsize


def _install_blockdiag_textarea_fix() -> None:
    # When a label doesn't fit its box, blockdiag retries with the font shrunk
    # to 80%, down to size 0. Old Pillow accepted a size-0 font (the label just
    # came out empty); current Pillow raises "font size must be greater than 0",
    # failing the whole render. Stop the retries at 0 instead: the label that
    # can't fit is left out, as before.
    from blockdiag.imagedraw import png

    original_textarea = png.ImageDrawExBase.textarea

    def textarea(self, box, string, font, **kwargs):
        if font.size <= 0:
            return
        return original_textarea(self, box, string, font, **kwargs)

    png.ImageDrawExBase.textarea = textarea


def main() -> int:
    _install_pkg_resources_shim()
    _install_pillow_shims()
    _install_blockdiag_textarea_fix()

    from nwdiag.command import main as nwdiag_main

    return nwdiag_main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
