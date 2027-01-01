# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Design properties of the interactive page that hold without a browser, read from the page fixture."""
import json
import re
from html.parser import HTMLParser

import pytest
from diagram_testkit import HERE, TOY


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.buttons, self.figures, self.lang, self._button = [], [], None, None
        self.tags, self.h1, self._h1 = [], "", False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append(tag)
        self._h1 = self._h1 or tag == "h1"
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "button":
            self._button = [a, ""]
            self.buttons.append(self._button)
        elif tag == "svg" and a.get("role") == "img":
            self.figures.append(a)

    def handle_data(self, data):
        self.h1 += data if self._h1 else ""
        if self._button:
            self._button[1] += data

    def handle_endtag(self, tag):
        self._h1 = self._h1 and tag != "h1"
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


def test_one_main_and_no_skipped_heading_level(text):
    tags = Page(text).tags
    assert tags.count("main") == tags.count("h1") == 1
    levels = [int(t[1]) for t in tags if re.fullmatch("h[1-6]", t)]
    assert all(b <= a + 1 for a, b in zip([0, *levels], levels))


def test_h1_states_the_claim_and_the_figure_the_title(text):
    h1 = Page(text).h1
    title = json.loads((TOY / "case.json").read_text(encoding="utf-8"))["title"]
    assert h1.strip() and title not in h1


def test_table_words_stay_whole_on_a_phone(text):
    assert re.search(r"th, td\.k \{[^}]*white-space: nowrap", text)
    assert re.search(r"^table \{[^}]*overflow-wrap: break-word", text, re.M)


def test_page_has_no_decorative_blur_or_rainbow(text):
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", text, re.S))
    assert css
    assert not re.search(r"backdrop-filter|conic-gradient", css)
