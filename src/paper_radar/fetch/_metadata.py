"""Helpers for optional fields in source JSON records."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit


def text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def records(value: object) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def web_url(value: object) -> str:
    value = text(value)
    if not value or any(character.isspace() for character in value):
        return ""
    try:
        url = urlsplit(value)
        return value if url.scheme in {"http", "https"} and url.hostname else ""
    except ValueError:
        return ""


class _AbstractText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag.split(":")[-1] in {"p", "sec", "title", "br", "list-item"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        self.handle_starttag(tag, [])

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def markup_text(value: object) -> str:
    parser = _AbstractText()
    parser.feed(text(value))
    parser.close()
    return text("".join(parser.parts))


def is_pdf(url: str) -> bool:
    return bool(re.search(r"\.pdf$", urlsplit(url).path, re.I))
