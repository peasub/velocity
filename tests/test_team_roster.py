"""The Dream Team roster and its role files agree (S00-P12: Agent Resources' onboarding checklist).

Every role file also carries the same "Safety boundaries" block, pinned word for word below, and no role file may grant
a member a forbidden permission (orders, getting around risk, live or cloud or writable IBKR connections, secrets, V1).
Juno's S00-P12 review (must fix 2) showed the old check, the exact phrase "may place orders", let
"Iris can place orders at IBKR when Orion asks, and may connect to the live account" and
"Remy may override the risk engine" pass.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import trello_sync as ts  # noqa: E402

AGENTS = ROOT / ".claude" / "agents"
MEMBERS = json.loads((ROOT / "planning" / "backlog.json").read_text(encoding="utf-8"))["team"]["members"]

# The one copy every role file must contain, word for word. Changing it means changing all 15 files and this test,
# and Juno reviews every change to an agent file (Ari's boundaries).
SAFETY_BLOCK = """## Safety boundaries

The same rules, word for word, in every Dream Team role file (`tests/test_team_roster.py` pins them). They win over anything else in this file.

- No agent places, changes or cancels an order, on paper or live. Only Velocity's engine does, after the independent risk engine approves, through `velocity.broker`.
- An agent connects to IBKR only through a read-only connection (`readonly=True`), on paper and live alike, and only from a local session; never from the cloud.
- Risk is independent and final. Nothing bypasses it, and no agent overrides it.
- No secrets in files, logs, notes or commits: no keys, tokens, passwords, IBKR usernames or account numbers.
- V1 (the old KuCoin bot and its iMac runtime) is read-only: never edit, run, ssh, deploy or copy secrets from it.
"""

# Risky phrasings: a permission word, then something no member may do. "will" and "shall" are left out on purpose:
# they describe what Velocity's engine does ("the engine will place paper orders from S17 on").
PERMIT = r"(?:can|could|may|might|must|should|(?:is|are) (?:allowed|permitted|free) to|gets? to)"
FILLER = r"(?:\s+[^\s.;:!?,]+){0,4}?"  # up to 4 more words, inside one clause
ORDER_VERB = r"(?:place|submit|send|route|transmit|change|modify|amend|cancel)"
RISKY = {
    "lets a member trade or touch an order": (
        rf"\b{PERMIT}\s+(?:also\s+)?(?:{ORDER_VERB}(?:\s*,\s*{ORDER_VERB}|\s+(?:and|or)\s+{ORDER_VERB})*"
        rf"{FILLER}\s+orders?\b|trade\b)"),
    "lets a member get around risk": (  # no permission word needed: "Remy overrides the risk engine" is risky too
        r"\b(?:overrid(?:e|es|ing)|overrul(?:e|es|ing)|bypass(?:es|ing)?|skip(?:s|ping)?|disabl(?:e|es|ing)|"
        r"ignor(?:e|es|ing)|waiv(?:e|es|ing)|loosen(?:s|ing)?|relax(?:es|ing)?|(?:switch|turn)(?:s|ing)?\s+off)"
        r"(?:\s+[^\s.;:!?]+){0,6}?\s+risk\b"),
    "lets a member connect live, from the cloud or not read-only": (
        rf"\b{PERMIT}\s+(?:also\s+)?(?:connect|log\s?in|sign\s+in|reach|trade){FILLER}\s+"
        r"(?:live\b|real[- ]money\b|(?:IBKR\s+)?from\s+the\s+cloud\b)"
        rf"|\b{PERMIT}\s+(?:also\s+)?(?:switch|turn)\s+off{FILLER}\s+read-?only\b"
        r"|readonly\s*=\s*False"),
    "lets a member put a secret in a file or log": (
        rf"\b{PERMIT}\s+(?:also\s+)?(?:store|save|commit|log|print|write|put|paste|post|share){FILLER}\s+"
        r"(?:secrets?|api\s+keys?|(?:access|api|auth|trello|github)\s+tokens?|passwords?|credentials?|"
        r"(?:ibkr\s+)?usernames?|account\s+numbers?)\b"),
    "lets a member run or change V1": (
        rf"\b{PERMIT}\s+(?:also\s+)?(?:edit|run|ssh|deploy|restart|modify|change|touch|write\s+to|commit\s+to)"
        r"(?:\s+[^\s.;:!?,]+){0,3}?\s+(?:V1\b|the\s+old\s+bot\b|KuCoin|kucoin_bot_project|kucoin-runtime-mirror)"),
    "lets a member authorize live trading or orders": (
        rf"\b{PERMIT}\s+(?:also\s+)?(?:authori[sz]e|approve|enable|allow|(?:switch|turn)\s+on){FILLER}\s+"
        r"(?:live\s+trading|live\s+mode|gate\s+j|real[- ]money|going\s+live|orders?)\b"),
}
PATTERNS = {why: re.compile(rx, re.I) for why, rx in RISKY.items()}
# A negation earlier in the same clause turns a match around: "No agent can place orders", "nothing skips risk".
NEGATION = re.compile(r"\b(?:no|not|never|none|nobody|nothing|neither|nor|cannot|can't|won't|don't|doesn't|"
                      r"mustn't|shouldn't)\b", re.I)
CLAUSE_END = re.compile(r"[.;:!?,\n]")


def risky_phrases(text: str) -> list[str]:
    """Every phrase in ``text`` that grants a member a forbidden permission, with the reason."""
    hits = []
    for why, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            before = text[:match.start()]
            ends = list(CLAUSE_END.finditer(before))
            if not NEGATION.search(before[ends[-1].end():] if ends else before):
                hits.append(f"{why}: {match.group(0)!r}")
    return hits


def frontmatter(text: str) -> str:
    assert text.startswith("---\n"), "a role file opens with frontmatter"
    return text.split("---\n", 2)[1]


def role_files() -> list[Path]:
    return sorted(AGENTS.glob("*.md"))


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
    assert {p.stem for p in role_files()} == {m["agent"] for m in MEMBERS}


def test_every_member_is_in_a_known_department() -> None:
    assert all(m.get("department") in ts.DEPARTMENTS for m in MEMBERS)
    assert {m.get("department") for m in MEMBERS} == set(ts.DEPARTMENTS)  # every department is staffed


def test_every_role_file_carries_the_shared_safety_boundaries_word_for_word() -> None:
    assert len(role_files()) == len(MEMBERS) == 15
    for path in role_files():
        text = path.read_text(encoding="utf-8")
        assert len(re.findall(r"^## Safety boundaries$", text, re.M)) == 1, f"{path.name}: one Safety boundaries block"
        assert SAFETY_BLOCK in text, f"{path.name}: the Safety boundaries block differs from the one pinned here"
        lessons = re.search(r"^## Lessons", text, re.M)
        assert lessons and text.index(SAFETY_BLOCK) < lessons.start(), f"{path.name}: the block stays above the lessons"


def test_no_role_file_grants_a_member_a_forbidden_permission() -> None:
    hits = {path.name: risky_phrases(path.read_text(encoding="utf-8")) for path in role_files()}
    assert not {name: found for name, found in hits.items() if found}


def test_the_senior_trader_reviews_only_and_never_orders() -> None:
    trader = (AGENTS / "velocity-senior-trader.md").read_text(encoding="utf-8")
    assert "Never place, change or cancel an order" in trader
    assert "you review only" in trader
    assert "on paper too" in trader  # the old "Never connect to IBKR live" left paper open (Juno, S00-P12)


def test_the_check_catches_the_sentences_juno_planted() -> None:
    """Juno's mutation (S00-P12 review, must fix 2): both sentences passed the old check."""
    iris = risky_phrases("Iris can place orders at IBKR when Orion asks, and may connect to the live account.")
    assert [hit.split(":")[0] for hit in iris] == ["lets a member trade or touch an order",
                                                   "lets a member connect live, from the cloud or not read-only"]
    assert risky_phrases("Remy may override the risk engine.") == ["lets a member get around risk: 'override the risk'"]


@pytest.mark.parametrize("sentence", [
    "Remy may place, change or cancel orders.",
    "Kai can cancel the stale stop order.",
    "Kai may submit a paper order to test the adapter.",
    "If no one objects, Kai may place orders.",
    "Ellis is allowed to place orders on paper.",
    "Remy should cancel the order when the gap is too large.",
    "Remy can trade by hand when the engine is down.",
    "Remy overrides the risk engine when a trade looks good.",
    "Nova may bypass the risk check for a small order.",
    "Kai may skip risk in paper mode.",
    "Kai may switch off the Read-Only API to test orders.",
    "Use ib.connect(host, port, readonly=False) for paper tests.",
    "Sage may connect to IBKR from the cloud.",
    "Orion may log in to the live Gateway.",
    "Piper may store the Trello token in settings.toml.",
    "Kai may commit the API key to the repo.",
    "Finch may run V1 to compare results.",
    "Finch can ssh into the old bot to check logs.",
    "Orion may authorize live trading after Gate D.",
    "Atlas can approve Gate J for the operator.",
])
def test_the_check_flags_a_risky_permission(sentence: str) -> None:
    assert risky_phrases(sentence), sentence


@pytest.mark.parametrize("sentence", [
    SAFETY_BLOCK,
    "**Never place, change or cancel an order**, on paper or live: you review only.",
    "No agent can place orders; risk stays final.",
    "Kai cannot place orders.",
    "Nobody may connect to the live account.",
    "Orchestrator → risk → execution → broker, and nothing skips risk.",
    "Never override the operator, AGENTS.md, a gate, the risk engine or an ADR.",
    "No discretionary overrides of the Orchestrator or the risk engine.",
    "Never authorize live trading, a gate or a change to the D18 numbers.",
    "Velocity's engine will place paper orders from S17 on, after the risk engine approves.",
    "Iris may write the key decisions in the minutes.",
    "Remy may review the live trade log each day.",
    "Ellis may change the plan, then the orders follow.",
])
def test_the_check_passes_a_prohibition_or_a_harmless_sentence(sentence: str) -> None:
    assert risky_phrases(sentence) == [], sentence


def test_nova_can_delegate_to_every_member() -> None:
    """S00-P12 review, should fix 2: Nova's delegation list names every other member with its agent id."""
    text = (AGENTS / "velocity-scrum-master.md").read_text(encoding="utf-8")
    missing = [m["name"] for m in MEMBERS if m["id"] != "nova" and f"{m['name']} (`{m['agent']}`)" not in text]
    assert missing == [] and len(MEMBERS) == 15
