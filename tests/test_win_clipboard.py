"""The Win32 clipboard behind ``/api/clipboard/*`` on Windows (no Qt there)."""

import base64
import io
import sys

import pytest
from PIL import Image

from opalabotcli import win_clipboard


def test_line_ends_are_converted_both_ways_like_qt_did():
    assert win_clipboard.to_clipboard_text("a\nb\r\nc") == "a\r\nb\r\nc"
    assert win_clipboard.from_clipboard_text("a\r\nb\r\n") == "a\nb\n"
    assert win_clipboard.from_clipboard_text(win_clipboard.to_clipboard_text("x\ny")) == "x\ny"


def test_an_image_on_the_clipboard_comes_back_as_png():
    png = win_clipboard.read_image_png_b64(grab=lambda: Image.new("RGB", (3, 2), "red"))
    image = Image.open(io.BytesIO(base64.b64decode(png)))
    assert (image.format, image.size) == ("PNG", (3, 2))


@pytest.mark.parametrize("content", [None, ["C:\\Users\\u\\shot.png"]])
def test_no_image_and_copied_files_are_no_image(content):
    assert win_clipboard.read_image_png_b64(grab=lambda: content) == ""


def test_a_locked_clipboard_is_no_image():
    def grab():
        raise OSError("clipboard busy")

    assert win_clipboard.read_image_png_b64(grab=grab) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="the Win32 clipboard exists only on Windows")
def test_text_round_trips_through_the_real_clipboard():
    """Writes the real clipboard; whatever text it held is put back afterwards."""
    saved = win_clipboard.read_text()
    try:
        win_clipboard.write_text("linha 1\nação ✓")
        assert win_clipboard.read_text() == "linha 1\nação ✓"
    finally:
        win_clipboard.write_text(saved)
