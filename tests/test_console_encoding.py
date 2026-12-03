"""The CLI must not crash when the console cannot encode Chinese text.

Windows defaults to a legacy code page unless the locale is switched to UTF-8,
and argparse writes help through the same stream.
"""
from __future__ import annotations

import sys

import pytest

from paper_radar.cli import _tolerate_narrow_console, main


class NarrowStream:
    """A text stream that fails on characters outside its encoding, like cp1252."""

    def __init__(self):
        self.written = []
        self.errors = "strict"

    def write(self, text):
        text.encode("cp1252", errors=self.errors)  # raises when strict
        self.written.append(text)
        return len(text)

    def flush(self):
        pass

    def reconfigure(self, *, errors=None):
        if errors is not None:
            self.errors = errors


def test_narrow_console_is_switch_to_replace(monkeypatch):
    out, err = NarrowStream(), NarrowStream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    _tolerate_narrow_console()
    assert out.errors == "replace"
    assert err.errors == "replace"


def test_help_succeeds_after_tolerance(monkeypatch):
    out, err = NarrowStream(), NarrowStream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    _tolerate_narrow_console()
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0
    assert any("usage" in text for text in out.written)


def test_help_crashes_without_tolerance(monkeypatch):
    """Documents why the guard exists: strict cp1252 cannot print the help text."""
    out = NarrowStream()
    monkeypatch.setattr(sys, "stdout", out)
    with pytest.raises(UnicodeEncodeError):
        out.write("论文雷达")


def test_tolerate_is_safe_without_reconfigure(monkeypatch):
    class Bare:
        def write(self, text):
            return len(text)

    monkeypatch.setattr(sys, "stdout", Bare())
    _tolerate_narrow_console()  # must not raise


def test_tolerate_ignores_reconfigure_errors(monkeypatch):
    class Exploding:
        def write(self, text):
            return len(text)

        def reconfigure(self, **_kwargs):
            raise OSError("closed")

    monkeypatch.setattr(sys, "stdout", Exploding())
    _tolerate_narrow_console()  # must not raise
