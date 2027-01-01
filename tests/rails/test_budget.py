# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Size ceilings for the text hosts load into a session, and the rails that text must keep."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import check_skills  # noqa: E402

MAX_BYTES = {
    "AGENTS.md": 3200,
    "skills/lt-module-fill/SKILL.md": 7000,
    "skills/lt-module-capture/SKILL.md": 4600,
    "skills/lt-module-answer/SKILL.md": 4700,
    "skills/lt-module-export/SKILL.md": 4700,
    "skills/lt-suite-setup/SKILL.md": 4700,
    "skills/mechanistic-diagram/SKILL.md": 4200,
}
MAX_RULE_BYTES = 1700
MAX_DESCRIPTION = 180
SKILLS = sorted(p.relative_to(REPO).as_posix() for p in REPO.glob("skills/*/SKILL.md"))
RULES = sorted(p.relative_to(REPO).as_posix() for p in REPO.glob("rules/*"))


@pytest.mark.parametrize("name", ["AGENTS.md", *RULES, *SKILLS])
def test_file_fits_its_byte_ceiling(name):
    # A new skill without a ceiling fails here with a KeyError.
    limit = MAX_RULE_BYTES if name in RULES else MAX_BYTES[name]
    size = len((REPO / name).read_bytes().replace(b"\r\n", b"\n"))
    assert size <= limit, f"{name} is {size} bytes; the ceiling is {limit}"


@pytest.mark.parametrize("name", SKILLS)
def test_description_fits_its_ceiling(name):
    frontmatter, _, _ = check_skills.parse_frontmatter((REPO / name).read_text(encoding="utf-8"))
    size = len(frontmatter["description"])
    assert size <= MAX_DESCRIPTION, f"{name} description is {size} characters"


@pytest.mark.parametrize("name", ["AGENTS.md", *RULES])
def test_always_loaded_text_keeps_all_nine_rails(name):
    # AGENTS.md and the rule file are the only rails a session holds before a skill loads.
    block = check_skills.safety_block(REPO)
    rails = [line for line in block.splitlines() if line[:1].isdigit()]
    assert [line[:2] for line in rails] == [f"{n}." for n in range(1, 10)]
    text = (REPO / name).read_text(encoding="utf-8")
    assert [line for line in rails if line not in text.splitlines()] == []


@pytest.mark.parametrize("name", ["shared/references/safety.md", "shared/references/browser-adapters.md"])
def test_shared_references_keep_the_working_limits_of_rule_6(name):
    # Rule 6 names the modules; these limits say how to read them (Lt terms 10.4.4).
    text = (REPO / name).read_text(encoding="utf-8")
    assert "One run at a time, no parallel requests; never enumerate courses or runs" in text


@pytest.mark.parametrize("name", SKILLS)
def test_a_quoted_section_exists_in_the_file_it_points_to(name):
    skill = (REPO / name).parent
    for doc in [skill / "SKILL.md", *skill.glob("references/*.md")]:
        for title, target in re.findall(r'"([^"\n]+)" in `(references/[^`]+\.md)`', doc.read_text(encoding="utf-8")):
            headings = re.findall(r"^#+ (.+)$", (skill / target).read_text(encoding="utf-8"), re.M)
            assert title in headings, f"{doc.name} names a section {title!r} that {target} does not have"
