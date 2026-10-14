"""The Dream Team roster and its role files agree (S00-P12: Agent Resources' onboarding checklist)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import trello_sync as ts  # noqa: E402

AGENTS = ROOT / ".claude" / "agents"
MEMBERS = json.loads((ROOT / "planning" / "backlog.json").read_text(encoding="utf-8"))["team"]["members"]


def frontmatter(text: str) -> str:
    assert text.startswith("---\n"), "a role file opens with frontmatter"
    return text.split("---\n", 2)[1]


def test_every_member_has_a_role_file_that_signs_with_its_id() -> None:
    for m in MEMBERS:
        path = AGENTS / f"{m['agent']}.md"
        assert path.exists(), f"{m['id']}: {path.name} is missing"
        text = path.read_text(encoding="utf-8")
        head = frontmatter(text)
        assert re.search(rf"^name: {re.escape(m['agent'])}$", head, re.M), m["id"]
        assert re.search(r"^effort: xhigh$", head, re.M), f"{m['id']}: effort: xhigh (operator, 2026-10-13: \"keep it at extra high\")"
        assert f'"by": "{m["id"]}"' in text, f"{m['id']}: the file must say how to sign"
        assert m["name"] in text and m["emoji"] in text, m["id"]


def test_every_role_file_is_on_the_roster() -> None:
    assert {p.stem for p in AGENTS.glob("*.md")} == {m["agent"] for m in MEMBERS}


def test_every_member_is_in_a_known_department() -> None:
    assert all(m.get("department") in ts.DEPARTMENTS for m in MEMBERS)
    assert {m.get("department") for m in MEMBERS} == set(ts.DEPARTMENTS)  # every department is staffed


def test_no_role_file_lets_a_member_place_orders() -> None:
    trader = (AGENTS / "velocity-senior-trader.md").read_text(encoding="utf-8")
    assert "Never place, change or cancel an order" in trader
    for path in AGENTS.glob("*.md"):
        assert "may place orders" not in path.read_text(encoding="utf-8").lower(), path.name
