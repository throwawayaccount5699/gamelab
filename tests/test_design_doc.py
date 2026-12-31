"""DESIGN.md, the direction of every screen: it says what was decided, in the maintainer's own words, and nothing that was dropped."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
FLAT = " ".join(TEXT.split())  # a phrase may run over a line's end

DROPPED = ("gothic", "theme build", "plain version", "kinds of page", "live page", "plain page", "draws afresh", "blackletter", "defineTheme",
           "popovertarget", "PUBLIC_NAV", "bare `<nav>`", "My roster, On my account")
WORDS = ("full website writtin in react", "Yes, both (Recommended)", "theme-neutral, dark (Recommended)", "All fine (Recommended)",
         "Merge: steps, then panel", "Dark neutral, colour only for states (Recommended)", "React with Astryx",
         "Keep '/' closed, lore is the front (Recommended)")
# A figure of an account stands as N, M or DATE. An age or a place with digits is one that slipped in.
FIGURE = re.compile(r"\b\d+ (?:days?|hours?) ago|\b(?:level|floor|stage|power|quality) \d|\b\d+ of \d+ ready|\b20\d\d-\d\d-\d\d", re.I)


@pytest.mark.parametrize("phrase", DROPPED)
def test_names_nothing_that_was_dropped(phrase):
    assert phrase.lower() not in FLAT.lower()


@pytest.mark.parametrize("words", WORDS)
def test_quotes_the_maintainer_exactly_in_section_1(words):
    section = TEXT.split("\n## 1. ")[1].split("\n## 2. ")[0]
    assert f'"{words}"' in section


def test_holds_no_figure_of_an_account():
    assert FIGURE.findall(TEXT) == []
    assert FIGURE.search("From your login 5 days ago") and FIGURE.search("Floor 12 of 40")


def test_the_index_of_the_documents_links_it():
    assert "](../DESIGN.md)" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
