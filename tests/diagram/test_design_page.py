# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Design properties of the interactive page that hold without a browser, read from the page fixture."""
import re
from html.parser import HTMLParser

import pytest
from diagram_testkit import HERE


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.buttons, self.figures, self.lang, self._button = [], [], None, None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "button":
            self._button = [a, ""]
            self.buttons.append(self._button)
        elif tag == "svg" and a.get("role") == "img":
            self.figures.append(a)

    def handle_data(self, data):
        if self._button:
            self._button[1] += data

    def handle_endtag(self, tag):
        if tag == "button":
            self._button = None


@pytest.fixture(scope="module")
def text():
    return (HERE / "fixtures" / "toy-case-page.html").read_text(encoding="utf-8")


def unnamed_buttons(text):
    return [a.get("id") for a, label in Page(text).buttons if not (label.strip() or a.get("aria-label", "").strip())]


def test_every_button_has_a_name(text):
    assert Page(text).buttons
    assert unnamed_buttons(text) == []
    assert unnamed_buttons('<button id="x"><svg></svg></button>') == ["x"]


def test_figure_is_named_and_page_has_a_language(text):
    page = Page(text)
    assert page.lang
    assert page.figures and all(f.get("aria-label", "").strip() for f in page.figures)


def test_page_has_no_decorative_blur_or_rainbow(text):
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", text, re.S))
    assert css
    assert not re.search(r"backdrop-filter|conic-gradient", css)
