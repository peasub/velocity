"""Tests for scripts/trello_sync.py against an in-memory Trello."""

from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import io
import itertools
import json
import re
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("trello_sync", ROOT / "scripts" / "trello_sync.py")
ts = importlib.util.module_from_spec(_spec)
sys.modules["trello_sync"] = ts
_spec.loader.exec_module(ts)


class FakeTrello:
    """The subset of the Trello REST API the sync uses, kept in memory."""

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self.board = {"id": "board000000000000000001", "shortLink": ts.BOARD_ID, "name": "VELOCITY BOT"}
        self.lists: dict[str, dict[str, Any]] = {}
        self.labels: dict[str, dict[str, Any]] = {}
        self.cards: dict[str, dict[str, Any]] = {}
        self.checklists: dict[str, dict[str, Any]] = {}
        self.actions: list[dict[str, Any]] = []
        self.writes: list[tuple[str, str]] = []
        self.calls = 0
        for color in ("green", "yellow", "orange", "red", "purple", "blue"):
            self._add(self.labels, {"name": "", "color": color, "idBoard": self.board["id"]})

    def _add(self, table: dict[str, dict[str, Any]], row: dict[str, Any]) -> dict[str, Any]:
        row = {"id": f"id{next(self._ids):06d}", **row}
        table[row["id"]] = row
        return row

    def _pos(self, value: Any, rows: list[dict[str, Any]]) -> float:
        if value == "top":
            return min((r.get("pos", 0) for r in rows), default=16384.0) / 2
        if value in (None, "bottom"):
            return max((r.get("pos", 0) for r in rows), default=0) + 16384.0
        return float(value)

    @staticmethod
    def _mentions(text: str) -> str:
        """Like Trello: an @mention at the start or after a space is stored lower-case; after a quote it is kept (seen
        on the live board, Juno's S00-P27 review, F4)."""
        return re.sub(r"(?<!\S)@[A-Za-z0-9_]+", lambda m: m.group(0).lower(), text)

    def _nudge(self, card: dict[str, Any]) -> dict[str, Any]:
        """Like Trello: a position another card in the list already holds gets moved."""
        while any(c is not card and c["idList"] == card["idList"] and c["pos"] == card["pos"]
                  for c in self.cards.values()):
            card["pos"] = float(card["pos"]) + 512.0
        return card

    # -- public helpers used by the tests
    def add_list(self, name: str) -> dict[str, Any]:
        return self._add(self.lists, {"name": name, "closed": False, "pos": self._pos(None, list(self.lists.values()))})

    def add_card(self, list_name: str, name: str, desc: str = "") -> dict[str, Any]:
        lst = next(x for x in self.lists.values() if x["name"] == list_name)
        return self._add(self.cards, {"name": name, "desc": desc, "idList": lst["id"], "idLabels": [],
                                      "due": None, "dueComplete": False, "closed": False, "pos": 1.0,
                                      "shortUrl": "https://trello.com/c/x"})

    def card(self, key: str) -> dict[str, Any]:
        found = [c for c in self.cards.values()
                 if (m := ts.ID_LINE.search(c["desc"])) and m.group(1) == key]
        assert len(found) == 1, (key, len(found))
        return found[0]

    def list_name(self, card: dict[str, Any]) -> str:
        return self.lists[card["idList"]]["name"]

    def items(self, card: dict[str, Any], checklist: str) -> list[tuple[str, str]]:
        cl = next(c for c in self.checklists.values() if c["idCard"] == card["id"] and c["name"] == checklist)
        return [(i["name"], i["state"]) for i in sorted(cl["checkItems"], key=lambda i: i["pos"])]

    # -- HTTP surface
    def request(self, method: str, path: str, params: dict[str, Any] | None = None,
                body: dict[str, Any] | None = None) -> Any:
        self.calls += 1
        body = body or {}
        parts = path.strip("/").split("/")
        if method != "GET":
            self.writes.append((method, path))
        if method == "GET":
            return self._get(parts, params or {})
        if method == "POST" and parts == ["lists"]:
            return self._add(self.lists, {"name": body["name"], "closed": False,
                                          "pos": self._pos(body.get("pos"), list(self.lists.values()))})
        if method == "POST" and parts == ["labels"]:
            return self._add(self.labels, {"name": body["name"], "color": body["color"]})
        if method == "PUT" and parts[0] == "labels":
            self.labels[parts[1]].update(body)
            return self.labels[parts[1]]
        if method == "POST" and parts == ["cards"]:
            row = {k: body[k] for k in ("name", "desc", "idList", "due", "dueComplete")}
            row["desc"] = self._mentions(row["desc"])
            row.update(idLabels=[x for x in body["idLabels"].split(",") if x], closed=False,
                       pos=float(body["pos"]), shortUrl="https://trello.com/c/new")
            return self._nudge(self._add(self.cards, row))
        if method == "PUT" and parts[0] == "cards" and len(parts) == 2:
            card = self.cards[parts[1]]
            for key, value in body.items():
                card[key] = [x for x in value.split(",") if x] if key == "idLabels" else value
            if "desc" in body:
                card["desc"] = self._mentions(card["desc"])
            self._nudge(card)
            return card
        if method == "POST" and parts == ["checklists"]:
            return self._add(self.checklists, {"name": body["name"], "idCard": body["idCard"],
                                               "checkItems": [], "pos": 1.0})
        if method == "POST" and parts[0] == "checklists" and parts[2] == "checkItems":
            cl = self.checklists[parts[1]]
            entry = {"id": f"it{next(self._ids):06d}", "name": self._mentions(body["name"]),
                     "state": "complete" if body.get("checked") else "incomplete",
                     "pos": self._pos(body.get("pos"), cl["checkItems"])}
            cl["checkItems"].append(entry)
            return entry
        if method == "PUT" and parts[0] == "cards" and parts[2] == "checkItem":
            for cl in self.checklists.values():
                for entry in cl["checkItems"]:
                    if entry["id"] == parts[3]:
                        entry.update(body)
                        return entry
            raise AssertionError("unknown check item")
        if method == "POST" and parts[0] == "cards" and parts[2:] == ["actions", "comments"]:
            card = self.cards[parts[1]]
            action = {"id": f"ac{next(self._ids):06d}", "type": "commentCard",
                      "date": f"2026-10-12T00:00:{len(self.actions):02d}.000Z",
                      "memberCreator": {"fullName": "Operator"},
                      "data": {"text": self._mentions(body["text"]), "card": {"id": card["id"], "name": card["name"]}}}
            self.actions.append(action)
            return action
        if method == "DELETE" and parts[0] == "checklists" and parts[2] == "checkItems":
            cl = self.checklists[parts[1]]
            cl["checkItems"] = [i for i in cl["checkItems"] if i["id"] != parts[3]]
            return {}
        raise AssertionError(f"unexpected {method} {path}")

    def _get(self, parts: list[str], params: dict[str, Any]) -> Any:
        if parts[0] == "cards" and parts[2:] == ["checklists"]:
            return [copy.deepcopy(c) for c in self.checklists.values() if c["idCard"] == parts[1]]
        if parts[0] == "boards" and len(parts) == 2:
            return {"id": self.board["id"], "name": self.board["name"]}
        tail = parts[2:]
        if tail == ["lists"]:
            return [copy.deepcopy(x) for x in self.lists.values() if not x["closed"]]
        if tail == ["labels"]:
            return [copy.deepcopy(x) for x in self.labels.values()]
        if tail == ["cards", "all"]:
            return [copy.deepcopy(x) for x in self.cards.values()]
        if tail == ["checklists"]:
            return [copy.deepcopy(c) for c in self.checklists.values() if not self.cards[c["idCard"]]["closed"]]
        if tail == ["actions"]:  # as Trello: newest first, older than ``before``, at most ``limit`` (default 50) and
            newest = self.actions[::-1]  # never more than a page, ts.COMMENT_PAGE, whatever the limit asked
            if params.get("before"):
                newest = newest[[a["id"] for a in newest].index(params["before"]) + 1:]
            return copy.deepcopy(newest[:min(int(params.get("limit", 50)), ts.COMMENT_PAGE)])
        raise AssertionError(f"unexpected GET {'/'.join(parts)}")

    # TrelloClient-compatible helpers used by Board.from_api
    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params)


def run_sync(fake: FakeTrello, backlog: dict[str, Any], *, dry_run: bool = False) -> list[str]:
    board = ts.Board.from_api(fake, ts.BOARD_ID)
    writer = ts.Writer(fake, dry_run=dry_run)
    return ts.sync(board, ts.desired_board(backlog), writer, fake)


def serve(monkeypatch: pytest.MonkeyPatch, fake: FakeTrello) -> None:
    """Point main() at the fake board: made-up credentials, the fake as the Trello client, and no live claims,
    which would change the team card."""
    monkeypatch.setattr(ts, "load_claims", lambda *args, **kwargs: [])
    monkeypatch.setattr(ts, "credentials", lambda: ("KEY", "TOKEN"))
    monkeypatch.setattr(ts, "TrelloClient", lambda *args, **kwargs: fake)


@pytest.fixture()
def backlog() -> dict[str, Any]:
    """The repo's plan, plus one open decision when the plan has none: the sync tests need one to work on."""
    data = ts.load_backlog()
    if all(d["status"] == "DONE" for d in data["decisions"]):
        data["decisions"].append({"id": "D98", "title": "Test decision", "due": "2026-12-01",
                                  "status": "NOT STARTED", "detail": "Synthetic open decision for the tests."})
    return data


def package(backlog: dict[str, Any], pid: str) -> dict[str, Any]:
    for sprint in backlog["sprints"]:
        for pkg in sprint["packages"]:
            if isinstance(pkg, dict) and pkg["id"] == pid:
                return pkg
    raise KeyError(pid)


# --------------------------------------------------------------------------- backlog


def test_repo_backlog_is_valid_and_dashboard_is_current() -> None:
    plan = ts.load_backlog()
    assert ts.validate(plan) == []
    assert (ROOT / "SPRINT_DASHBOARD.md").read_text(encoding="utf-8") == ts.render_dashboard(plan)


def test_validation_reports_each_problem(backlog: dict[str, Any]) -> None:
    broken = copy.deepcopy(backlog)
    first = broken["sprints"][0]["packages"][0]
    first["status"] = "STARTED"
    first["depends"] = ["NOPE"]
    broken["sprints"][0]["packages"][1]["id"] = first["id"]
    broken["sprints"][1]["start"] = "2026-13-01"
    broken["decisions"][0]["status"] = "DONE"
    broken["decisions"][0].pop("answer", None)
    package(broken, "S00-P04").update(status="BLOCKED", blocked_reason="")
    errors = "\n".join(ts.validate(broken))
    assert "status 'STARTED'" in errors
    assert "unknown id 'NOPE'" in errors
    assert f"duplicate id '{first['id']}'" in errors
    assert "not a real date" in errors
    assert "needs the operator's answer" in errors
    assert "BLOCKED needs a blocked_reason" in errors


def test_every_card_carries_its_id_and_a_known_list(backlog: dict[str, Any]) -> None:
    desired = ts.desired_board(backlog)
    keys = [c.key for c in desired.cards]
    assert len(keys) == len(set(keys))
    for card in desired.cards:
        assert ts.ID_LINE.search(card.desc).group(1) == card.key
        assert card.list_name in ts.LIST_ORDER and card.list_name != ts.INBOX
        assert len(card.name) < 200 and len(card.desc) < ts.MAX_TEXT


# --------------------------------------------------------------------------- sync


def test_first_sync_builds_the_board_and_second_sync_changes_nothing(backlog: dict[str, Any]) -> None:
    backlog = copy.deepcopy(backlog)
    # Fix the states this test checks, so it does not depend on how far the live plan has moved.
    backlog["current_sprints"] = ["S00"]
    package(backlog, "S00-P01").update(status="NOT STARTED", tasks=["Task one", "Task two"])
    package(backlog, "S00-P01").pop("notes", None)  # a needs_reply note would move it to "Your decisions"
    package(backlog, "S00-P04").update(status="BLOCKED", blocked_reason="waiting for access")
    package(backlog, "S01-P01").update(status="NOT STARTED")
    gate_d = next(g for g in backlog["gates"] if g["id"] == "GATE-D")
    gate_d["status"] = "NOT STARTED"
    gate_d.pop("notes", None)  # S08-P07's needs_reply question would move it to "Your decisions"
    fake = FakeTrello()
    log = run_sync(fake, backlog)
    desired = ts.desired_board(backlog)
    assert [x["name"] for x in sorted(fake.lists.values(), key=lambda x: x["pos"])] == list(ts.LIST_ORDER)
    assert len(fake.labels) == 10, "the six default colour labels are reused, not duplicated"
    assert len(fake.cards) == len(desired.cards) and len(log) == len(fake.writes)
    s00_p01 = fake.card("S00-P01")
    assert fake.list_name(s00_p01) == ts.THIS_SPRINT
    assert fake.list_name(fake.card("S00-P07")) == ts.DONE and fake.card("S00-P07")["dueComplete"] is True
    assert fake.list_name(fake.card("S00-P04")) == ts.BLOCKED
    assert fake.list_name(fake.card("S01-P01")) == ts.BACKLOG
    open_id = next(d["id"] for d in backlog["decisions"] if d["status"] != "DONE")
    done_id = next(d["id"] for d in backlog["decisions"] if d["status"] == "DONE")
    assert fake.list_name(fake.card(open_id)) == ts.DECISIONS
    assert fake.list_name(fake.card(done_id)) == ts.DONE
    assert fake.list_name(fake.card("GATE-D")) == ts.GATES
    assert fake.items(s00_p01, ts.CHECKLIST_TASKS)[0] == (package(backlog, "S00-P01")["tasks"][0], "incomplete")
    assert ("Map repo structure, size and core trading path (research 01, 05)", "complete") in \
        fake.items(fake.card("S00-P02"), ts.CHECKLIST_TASKS)

    fake.writes.clear()
    assert run_sync(fake, backlog) == []
    assert fake.writes == []


def test_every_page_of_comments_is_read_so_no_reply_is_posted_twice(backlog: dict[str, Any],
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-10-28: the board passed 1000 comments, Trello's most per request, so the oldest Claude replies fell out of
    view and the sync posted 7 of them again. Every page is read now (here pages of 7)."""
    monkeypatch.setattr(ts, "COMMENT_PAGE", 7)
    fake = FakeTrello()
    run_sync(fake, backlog)
    assert len(fake.actions) > 7 * 3
    assert len(ts.Board.from_api(fake, ts.BOARD_ID).comments) == len(fake.actions)
    fake.writes.clear()
    assert run_sync(fake, backlog) == [] and fake.writes == []
    # A board that ignores "before" would return the newest page forever: the sync stops instead (Juno, F3).
    class Stuck:
        def get(self, path: str, **params: Any) -> Any:
            return [{"id": f"a{i}", "type": "commentCard"} for i in range(7)]
    with pytest.raises(RuntimeError, match="already read"):
        ts.board_comments(Stuck(), "board")


def test_a_mention_in_an_item_is_compared_as_trello_stores_it(backlog: dict[str, Any]) -> None:
    """Trello stores "@BotFather" in a checklist item as "@botfather"; the sync must not remove and re-add it, nor an
    item stored earlier with its capitals (Juno's S00-P27 review, F4)."""
    backlog = copy.deepcopy(backlog)
    package(backlog, "S01-P01")["tasks"].append("Create the bot with @BotFather")
    fake = FakeTrello()
    run_sync(fake, backlog)
    items = fake.items(fake.card("S01-P01"), ts.CHECKLIST_TASKS)
    assert ("Create the bot with @botfather", "incomplete") in items
    fake.writes.clear()
    assert run_sync(fake, backlog) == []
    stored = next(i for c in fake.checklists.values() for i in c["checkItems"] if "@botfather" in i["name"])
    stored["name"] = "Create the bot with @BotFather"  # as an older sync or a quote left it
    assert run_sync(fake, backlog) == []


def test_status_and_task_changes_move_the_card_and_tick_items(backlog: dict[str, Any]) -> None:
    backlog = copy.deepcopy(backlog)  # S00-P01 as this test was written for, whatever the live plan says now
    package(backlog, "S00-P01").update(status="BLOCKED", blocked_reason="Needs the iMac.", tasks=["Task one", "Task two"])
    package(backlog, "S00-P01").pop("notes", None)  # a needs_reply note would move it to "Your decisions"
    fake = FakeTrello()
    run_sync(fake, backlog)
    changed = copy.deepcopy(backlog)
    pkg = package(changed, "S00-P01")
    pkg["status"] = "IN PROGRESS"
    pkg["tasks"][0] = {"t": pkg["tasks"][0], "done": True}
    pkg["tasks"].append("A brand new task")
    fake.writes.clear()
    log = run_sync(fake, changed)
    card = fake.card("S00-P01")
    assert fake.list_name(card) == ts.IN_PROGRESS
    assert fake.items(card, ts.CHECKLIST_TASKS)[0][1] == "complete"
    assert fake.items(card, ts.CHECKLIST_TASKS)[-1] == ("A brand new task", "incomplete")
    # One card update (list and status line), one tick, one new item; and the Dream Team card's report
    # (S00-P11), which counts blocked packages, so S00-P01 leaving BLOCKED updates it too.
    assert len(log) == 4, log
    assert log[0] == "update 'Dream Team: who is doing what' (desc)"
    pkg["status"] = "DONE"
    run_sync(fake, changed)
    assert fake.list_name(card) == ts.DONE and card["dueComplete"] is True
    assert all(state == "complete" for _, state in fake.items(card, ts.CHECKLIST_ACCEPTANCE))


def test_removed_item_is_deleted_and_removed_card_is_archived_not_deleted(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    run_sync(fake, backlog)
    changed = copy.deepcopy(backlog)
    package(changed, "S01-P01")["tasks"].pop()
    sprint = next(s for s in changed["sprints"] if s["id"] == "S01")
    gone = sprint["packages"].pop()
    run_sync(fake, changed)
    stale = fake.card(gone["id"])
    assert stale["closed"] is True and stale["id"] in fake.cards
    assert len(fake.items(fake.card("S01-P01"), ts.CHECKLIST_TASKS)) == len(package(changed, "S01-P01")["tasks"])
    # Putting it back reopens the same card instead of creating a duplicate.
    run_sync(fake, backlog)
    assert fake.card(gone["id"])["closed"] is False


def test_operator_cards_and_checklists_are_never_touched(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    run_sync(fake, backlog)
    idea = fake.add_card(ts.INBOX, "Idea: look at earnings drift", "my note")
    loose = fake.add_card(ts.BACKLOG, "Call IBKR about API access")
    target = fake.card("S00-P01")
    notes = fake._add(fake.checklists, {"name": "My notes", "idCard": target["id"], "pos": 9.0,
                                        "checkItems": [{"id": "mine1", "name": "ask about UPS",
                                                        "state": "incomplete", "pos": 1.0}]})
    before = copy.deepcopy([idea, loose, notes])
    fake.writes.clear()
    assert run_sync(fake, backlog) == []
    assert [idea, loose, notes] == before


def test_operator_moves_are_reported_then_reset(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    run_sync(fake, backlog)
    fake.add_card(ts.INBOX, "Idea: sector rotation filter", "maybe for VH-04")
    open_decision = next(d for d in backlog["decisions"] if d["status"] != "DONE")
    card = fake.card(open_decision["id"])
    done_list = next(x for x in fake.lists.values() if x["name"] == ts.DONE)
    card["idList"] = done_list["id"]
    fake.actions.append({"type": "commentCard", "date": "2026-10-11T15:00:00.000Z",
                         "memberCreator": {"fullName": "Operator"},
                         "data": {"text": "Drive is authorized", "card": {"name": card["name"]}}})
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID, with_comments=True), ts.desired_board(backlog))
    assert "Idea: sector rotation filter" in text and "maybe for VH-04" in text
    assert f"{card['name']}: on the board in 'Done'" in text
    assert "Drive is authorized" in text
    run_sync(fake, backlog)
    assert fake.list_name(fake.card(open_decision["id"])) == ts.DECISIONS


def test_duplicate_managed_cards_are_archived(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    run_sync(fake, backlog)
    original = fake.card("GATE-A")
    copy_card = fake._add(fake.cards, {k: v for k, v in copy.deepcopy(original).items() if k != "id"})
    run_sync(fake, backlog)
    assert sum(1 for c in fake.cards.values()
               if "velocity-id: GATE-A" in c["desc"] and not c["closed"]) == 1
    assert copy_card["id"] in fake.cards


def test_dry_run_writes_nothing(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    log = run_sync(fake, backlog, dry_run=True)
    assert len(log) > 100 and fake.writes == []


# --------------------------------------------------------------------------- client


class _Response(io.BytesIO):
    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def test_client_sends_credentials_only_in_the_header_and_retries_429() -> None:
    seen: list[Any] = []
    attempts = iter([429, 200])

    def opener(req: Any, timeout: float = 30) -> _Response:
        seen.append(req)
        code = next(attempts)
        if code == 429:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"slow down"))
        return _Response(json.dumps({"id": "x"}).encode())

    sleeps: list[float] = []
    client = ts.TrelloClient("KEY123", "TOKEN456", opener=opener, sleep=sleeps.append, min_interval=0)
    assert client.post("/cards", {"name": "n"}) == {"id": "x"}
    assert len(seen) == 2 and sleeps == [2.0]
    for req in seen:
        assert "TOKEN456" not in req.full_url and "KEY123" not in req.full_url
        assert 'oauth_token="TOKEN456"' in req.get_header("Authorization")
    assert "TOKEN456" not in repr(client)


def test_client_errors_never_include_credentials() -> None:
    def opener(req: Any, timeout: float = 30) -> _Response:
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"invalid token"))

    client = ts.TrelloClient("KEY123", "TOKEN456", opener=opener, sleep=lambda _: None, min_interval=0)
    with pytest.raises(ts.TrelloError) as err:
        client.get("/boards/x")
    assert "401" in str(err.value) and "TOKEN456" not in str(err.value) and "KEY123" not in str(err.value)


def test_apply_without_credentials_refuses(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("TRELLO_KEY", raising=False)
    monkeypatch.delenv("TRELLO_TOKEN", raising=False)
    monkeypatch.setattr(ts, "keychain", lambda service: "")
    # Not a stub: main() checks the credentials first, so this test never depends on git's state (Juno's S00-P15
    # review, R2-5: the old stub returned None and hid the order).
    monkeypatch.setattr(ts, "stale_checkout", lambda: pytest.fail("--apply checks the credentials before the checkout"))
    assert ts.main(["--apply"]) == 2
    assert "No Trello credentials" in capsys.readouterr().err


def test_apply_with_credentials_refuses_a_stale_checkout_before_reading_the_board(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Juno's S00-P17 review, F6: the guard's place in main() is pinned, not only stale_checkout() on its own."""
    monkeypatch.setenv("TRELLO_KEY", "fake-key")
    monkeypatch.setenv("TRELLO_TOKEN", "fake-token")
    monkeypatch.setattr(ts, "stale_checkout", lambda: "this checkout is not on main")
    monkeypatch.setattr(ts, "read_board", lambda *a, **k: pytest.fail("a stale checkout never reads the board"))
    assert ts.main(["--apply"]) == 3
    assert "Refused: this checkout is not on main" in capsys.readouterr().err


# --------------------------------------------------------------------------- notes and comments


def test_notes_reach_the_cards_and_the_session_notes_card(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    changed = copy.deepcopy(backlog)
    decision = next(d for d in changed["decisions"] if d["status"] != "DONE")
    decision["notes"] = [{"date": "2026-10-12", "from": "You", "text": "Use the US listing"}]
    changed["session_notes"] = [{"date": "2026-10-11", "text": "older note"},
                                {"date": "2026-10-12", "text": "newest note"}]
    run_sync(fake, changed)
    desc = fake.card(decision["id"])["desc"]
    assert "**Conversation**" in desc and "**You:** Use the US listing" in desc
    notes_card = fake.card(ts.NOTES_KEY)
    assert fake.list_name(notes_card) == ts.NOTES
    assert notes_card["name"] == "Latest session notes (2026-10-12)"
    assert notes_card["desc"].index("newest note") < notes_card["desc"].index("older note")
    assert notes_card["due"] is None and notes_card["idLabels"] == []
    fake.writes.clear()
    assert run_sync(fake, changed) == [] and fake.writes == []


def test_report_shows_only_comments_after_the_watermark(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    run_sync(fake, backlog)
    for when, text in (("2026-10-11T03:00:00.000Z", "already recorded"), ("2026-10-12T09:00:00.000Z", "brand new")):
        fake.actions.append({"type": "commentCard", "date": when, "memberCreator": {"fullName": "Operator"},
                             "data": {"text": text, "card": {"name": "D1 · x"}}})
    board = ts.Board.from_api(fake, ts.BOARD_ID, with_comments=True)
    text = ts.report(board, ts.desired_board(backlog), "2026-10-11T03:29:33.278Z")
    assert "brand new" in text and "already recorded" not in text


def test_bad_notes_are_rejected(backlog: dict[str, Any]) -> None:
    broken = copy.deepcopy(backlog)
    broken["decisions"][0]["notes"] = [{"date": "yesterday", "from": "You", "text": "x"}]
    broken["session_notes"] = [{"text": "no date"}]
    broken["comments_read_through"] = "soon"
    errors = "\n".join(ts.validate(broken))
    assert "note date must be a real day, YYYY-MM-DD" in errors
    assert "session_notes entries need" in errors
    assert "comments_read_through must be" in errors


# --------------------------------------------------------------------------- ordering


def test_placements_move_only_what_is_out_of_order() -> None:
    assert ts.placements(["a", "b", "c"], {"a": 1.0, "b": 2.0, "c": 3.0}) == {}
    assert ts.placements(["a", "x", "b"], {"a": 1.0, "b": 2.0}) == {"x": 1.5}
    assert ts.placements(["x", "a"], {"a": 4.0}) == {"x": 2.0}
    assert ts.placements(["a", "x"], {"a": 4.0}) == {"x": 4.0 + ts.STEP}
    swapped = ts.placements(["a", "b", "c", "d"], {"b": 1.0, "a": 2.0, "c": 3.0, "d": 4.0})
    assert len(swapped) == 1
    final = {"a": 2.0, "b": 1.0, "c": 3.0, "d": 4.0, **swapped}
    assert sorted(final, key=final.get) == ["a", "b", "c", "d"]


def ordered_keys(fake: FakeTrello, list_name: str) -> list[str]:
    cards = [c for c in fake.cards.values() if not c["closed"] and fake.list_name(c) == list_name]
    return [ts.ID_LINE.search(c["desc"]).group(1) for c in sorted(cards, key=lambda c: c["pos"])]


def test_inserting_cards_settles_in_one_sync(backlog: dict[str, Any]) -> None:
    plain = copy.deepcopy(backlog)
    plain.pop("session_notes", None)
    fake = FakeTrello()
    run_sync(fake, plain)
    changed = copy.deepcopy(plain)
    changed["session_notes"] = [{"date": "2026-10-12", "text": "first note"}]
    changed["decisions"].append({"id": "D99", "title": "Earliest decision", "due": "2026-10-01",
                                 "status": "NOT STARTED", "detail": "x"})
    fake.writes.clear()
    log = run_sync(fake, changed)
    creates = [line for line in log if line.startswith("create card")]
    assert len(creates) == 2 and len(log) == 3, log  # notes card + its comment, D99 at the top; nothing else moves
    desired = ts.desired_board(changed)
    for list_name in ts.LIST_ORDER:
        assert ordered_keys(fake, list_name) == [c.key for c in desired.cards if c.list_name == list_name]
    fake.writes.clear()
    assert run_sync(fake, changed) == [] and fake.writes == []


# --------------------------------------------------------------------------- comments


def test_claude_notes_are_posted_as_comments_once_and_not_reported_back(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    decision = next(d for d in changed["decisions"] if d["status"] != "DONE")
    decision["notes"] = [{"date": "2026-10-12", "from": "You", "text": "What about TSX names?"},
                         {"date": "2026-10-12", "from": "Claude", "text": "Manual tickets or skip them."}]
    fake = FakeTrello()
    run_sync(fake, changed)
    card = fake.card(decision["id"])
    on_card = [a["data"]["text"] for a in fake.actions if a["data"]["card"]["id"] == card["id"]]
    assert on_card == [f"{ts.CLAUDE_PREFIX} (2026-10-12): Manual tickets or skip them."]
    expected = sum(len(c.comments) for c in ts.desired_board(changed).cards)
    assert len(fake.actions) == expected
    fake.writes.clear()
    assert run_sync(fake, changed) == [] and fake.writes == []
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID), ts.desired_board(changed), None)
    assert "## New comments (0)" in text


def test_inbox_replies_are_posted_once_and_mark_the_idea_answered(backlog: dict[str, Any]) -> None:
    fake = FakeTrello()
    run_sync(fake, backlog)
    idea = fake.add_card(ts.INBOX, "Connect IBKR please")
    idea["shortUrl"] = "https://trello.com/c/AbCd1234"
    before = {k: v for k, v in idea.items()}
    changed = copy.deepcopy(backlog)
    changed["inbox_replies"] = [{"card": "AbCd1234", "date": "2026-10-12", "text": "Steps are on S00-P09."}]
    assert ts.validate(changed) == []
    run_sync(fake, changed)
    on_idea = [a["data"]["text"] for a in fake.actions if a["data"]["card"]["id"] == idea["id"]]
    assert on_idea == [f"{ts.CLAUDE_PREFIX} (2026-10-12): Steps are on S00-P09."]
    assert idea == before, "a reply never edits the operator's card"
    fake.writes.clear()
    assert run_sync(fake, changed) == []
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID), ts.desired_board(changed), None)
    assert "Connect IBKR please (https://trello.com/c/AbCd1234) [answered]" in text
    broken = copy.deepcopy(changed)
    broken["inbox_replies"][0]["card"] = "https://trello.com/c/AbCd1234"
    assert any("inbox_replies" in e for e in ts.validate(broken))


def test_a_recorded_operator_comment_is_never_reposted_as_claudes(backlog: dict[str, Any]) -> None:
    # 2026-11-28: an inbox_replies entry that only records the operator's words ("from": "You") was posted back on
    # the card under Claude's name. Like package notes, only the team's replies are posted.
    fake = FakeTrello()
    run_sync(fake, backlog)
    card = fake.add_card(ts.INBOX, "anything new?")
    card["shortUrl"] = "https://trello.com/c/AbCd1234"
    changed = copy.deepcopy(backlog)
    changed["inbox_replies"] = [{"card": "AbCd1234", "date": "2026-10-12", "from": "You", "text": "anything new here?"}]
    assert ts.validate(changed) == []
    assert "AbCd1234" not in ts.desired_board(changed).inbox_replies
    run_sync(fake, changed)
    assert [a for a in fake.actions if a["data"]["card"]["id"] == card["id"]] == []
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID), ts.desired_board(changed), None)
    assert "anything new? (https://trello.com/c/AbCd1234) [NEW]" in text
    changed["inbox_replies"].append({"card": "AbCd1234", "date": "2026-10-12", "by": "nova", "text": "Yes, three."})
    run_sync(fake, changed)
    on_card = [a["data"]["text"] for a in fake.actions if a["data"]["card"]["id"] == card["id"]]
    assert len(on_card) == 1 and on_card[0].endswith("(2026-10-12): Yes, three.")


def test_trello_lowercasing_mentions_does_not_cause_repeat_updates(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    decision = next(d for d in changed["decisions"] if d["status"] != "DONE")
    decision["notes"] = [{"date": "2026-10-12", "from": "Claude", "text": "Create a bot with @BotFather first."}]
    fake = FakeTrello()
    run_sync(fake, changed)
    assert "@botfather" in fake.card(decision["id"])["desc"]
    fake.writes.clear()
    assert run_sync(fake, changed) == [] and fake.writes == []


# --------------------------------------------------------------------------- questions wait in 'Your decisions'


def waiting_free_done_decision(backlog: dict[str, Any]) -> dict[str, Any]:
    return next(d for d in backlog["decisions"] if d["status"] == "DONE" and ts.open_question(d) is None)


def test_a_question_waits_in_your_decisions_until_the_operator_answers(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    decision = waiting_free_done_decision(changed)
    decision["notes"].append({"date": "2026-10-12", "from": "Claude", "text": "Reply go and I'll move the files.",
                              "needs_reply": True})
    assert ts.validate(changed) == []
    card = next(c for c in ts.desired_board(changed).cards if c.key == decision["id"])
    assert card.list_name == ts.DECISIONS and ts.LABEL_NEEDS_YOU[0] in card.labels
    assert "Waiting on you** (asked 2026-10-12)" in card.desc and "goes back to 'Done'" in card.desc
    fake = FakeTrello()
    run_sync(fake, changed)
    assert fake.list_name(fake.card(decision["id"])) == ts.DECISIONS
    waiting = {c.key for c in ts.desired_board(changed).cards if c.key in
               {d["id"] for d in changed["decisions"] if ts.open_question(d)}}
    leading = ordered_keys(fake, ts.DECISIONS)[:len(waiting)]
    assert set(leading) == waiting and decision["id"] in leading, "waiting cards lead the list"
    decision["notes"].append({"date": "2026-10-12", "from": "You", "text": "go"})
    run_sync(fake, changed)
    back = fake.card(decision["id"])
    assert fake.list_name(back) == ts.DONE
    assert fake.labels and not any(fake.labels[i]["name"] == ts.LABEL_NEEDS_YOU[0] for i in back["idLabels"])
    fake.writes.clear()
    assert run_sync(fake, changed) == [] and fake.writes == []


def test_a_question_on_a_package_or_gate_also_waits_in_your_decisions(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    pkg = package(changed, "S00-P08")
    pkg.setdefault("notes", []).append({"date": "2026-10-12", "from": "Claude",
                                        "text": "Should notes also go to Telegram?", "needs_reply": True})
    gate = changed["gates"][0]
    gate.setdefault("notes", []).append({"date": "2026-10-12", "from": "Claude",
                                         "text": "Tell me the pass bar you want.", "needs_reply": True})
    assert ts.validate(changed) == []
    cards = {c.key: c for c in ts.desired_board(changed).cards}
    for key in ("S00-P08", gate["id"]):
        assert cards[key].list_name == ts.DECISIONS and ts.LABEL_NEEDS_YOU[0] in cards[key].labels
    assert cards["S00-P08"].labels.count(ts.LABEL_NEEDS_YOU[0]) == 1


def test_a_question_must_say_whether_it_needs_a_reply(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    decision = waiting_free_done_decision(changed)
    notes = decision["notes"]
    notes.append({"date": "2026-10-12", "from": "Claude", "text": "Which name pattern is the standard?"})
    assert any("asks the operator something" in e for e in ts.validate(changed))
    notes[-1]["needs_reply"] = False
    assert ts.validate(changed) == []
    notes[-1]["needs_reply"] = "yes"
    assert any("needs_reply must be true or false" in e for e in ts.validate(changed))
    del notes[-1]["needs_reply"]
    notes.append({"date": "2026-10-12", "from": "You", "text": "the new one"})
    assert ts.validate(changed) == [], "an answered question needs no flag"
    notes[-1]["needs_reply"] = True
    assert any("only on Claude's notes" in e for e in ts.validate(changed))


def test_dashboard_and_report_list_what_waits(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    decision = waiting_free_done_decision(changed)
    decision["notes"].append({"date": "2026-10-12", "from": "Claude", "text": "Your call?", "needs_reply": True})
    name = f"{decision['id']} · {decision['title']} (asked 2026-10-12)"
    assert "## Waiting on you" in ts.render_dashboard(changed) and name in ts.render_dashboard(changed)
    fake = FakeTrello()
    run_sync(fake, changed)
    desired = ts.desired_board(changed)
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID), desired, None)
    assert f"## Waiting on you ({len(desired.waiting)};" in text and name in text


# --------------------------------------------------------------------------- --verify


def test_verify_reports_the_connection_and_whether_the_board_matches(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    backlog = ts.load_backlog()  # --verify reads the repo's plan, so the fake board must mirror that exact plan
    fake = FakeTrello()
    run_sync(fake, backlog)
    serve(monkeypatch, fake)
    assert ts.main(["--verify"]) == 0
    assert "Trello connection OK: the board matches the plan" in capsys.readouterr().out
    writes = len(fake.writes)
    moved = fake.card(backlog["decisions"][0]["id"])
    moved["idList"] = next(i for i, x in fake.lists.items() if x["name"] == ts.BACKLOG)
    assert ts.main(["--verify"]) == 3
    out = capsys.readouterr().out
    assert "does not match the plan yet: 1 change(s) pending" in out and backlog["decisions"][0]["id"] in out
    assert len(fake.writes) == writes, "--verify never writes"

    class Down:
        def get(self, path: str, **params: Any) -> Any:
            raise ts.TrelloError("GET /boards/x failed with HTTP 401: invalid token")

    monkeypatch.setattr(ts, "TrelloClient", lambda *args, **kwargs: Down())
    assert ts.main(["--verify"]) == 1
    assert "Trello check FAILED: cannot read the board" in capsys.readouterr().out
    monkeypatch.setattr(ts, "credentials", lambda: None)
    assert ts.main(["--verify"]) == 2
    assert "no credentials" in capsys.readouterr().out


# --------------------------------------------------------------------------- the Dream Team


def test_team_notes_are_signed_by_the_member_and_not_reported_back(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    decision = next(d for d in changed["decisions"] if d["status"] != "DONE")
    decision["notes"] = [{"date": "2026-10-12", "from": "Claude", "by": "kai", "text": "Built and tested."}]
    fake = FakeTrello()
    run_sync(fake, changed)
    card = fake.card(decision["id"])
    on_card = [a["data"]["text"] for a in fake.actions if a["data"]["card"]["id"] == card["id"]]
    assert on_card == ["🔧 Kai · Senior developer (2026-10-12): Built and tested."]
    assert "**Kai:** Built and tested." in card["desc"]
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID), ts.desired_board(changed), None)
    assert "## New comments (0)" in text  # the team's own comments are never read back as the operator's


def test_team_card_shows_members_activity_and_claims(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    changed["team"]["log"] = [{"date": "2026-10-12", "by": "vera", "item": "S05-P05", "did": "All checks pass."}]
    claims = [{"package": "S06-P01", "by": "cloud", "agent": "rowan", "at": "2026-10-12T05:40:00Z"}]
    card = next(c for c in ts.desired_board(changed, claims).cards if c.key == ts.TEAM_KEY)
    assert card.list_name == ts.NOTES
    assert "- S06-P01: Rowan (cloud run, since 2026-10-12 05:40 UTC)" in card.desc
    assert "🧪 **Vera**, Tester: 2026-10-12 · S05-P05: All checks pass." in card.desc
    assert "**Juno**, Reviewer: no activity yet" in card.desc
    assert card.comments == ["🧪 Vera · Tester (2026-10-12): S05-P05: All checks pass."]
    assert "| 🧪 Vera | Tester | 2026-10-12 · S05-P05: All checks pass. |" in ts.render_dashboard(changed)


def members_section(desc: str) -> list[str]:
    """The Dream Team card's "Members and their latest activity" lines: department headings and member bullets."""
    part = desc.split("**Members and their latest activity**", 1)[1].split("\n\n**Daily loop**", 1)[0]
    return [line for line in part.splitlines()[1:] if line]


def test_team_card_shows_the_7_departments_with_every_member_once(backlog: dict[str, Any]) -> None:
    """S00-P12 review, should fix 6: the 7 departments in AGENTS.md's order, all 15 members, each once, in their own."""
    members = backlog["team"]["members"]
    card = next(c for c in ts.desired_board(backlog, []).cards if c.key == ts.TEAM_KEY)
    lines = members_section(card.desc)
    headings = [line.strip("*") for line in lines if re.fullmatch(r"\*[^*]+\*", line)]
    assert headings == list(ts.DEPARTMENTS) == ["Leadership", "Agent Resources", "Program office", "Engineering",
                                                "Research", "Trading desk", "Quality"]
    bullets = [line for line in lines if line.startswith("- ")]
    assert len(members) == len(bullets) == 15 and len(lines) == 7 + 15  # nothing else: no stray bullet lines
    placed, department = {}, ""
    for line in lines:
        if line in (f"*{d}*" for d in ts.DEPARTMENTS):
            department = line.strip("*")
            continue
        found = [m for m in members if line.startswith(f"- {m['emoji']} **{m['name']}**, {m['role']}: ")]
        assert len(found) == 1 and found[0]["name"] not in placed, line
        placed[found[0]["name"]] = department
    assert placed == {m["name"]: m["department"] for m in members}


def test_a_multi_line_did_stays_one_bullet_one_comment_and_one_table_row(backlog: dict[str, Any]) -> None:
    """S00-P12 review, must fix 3: Iris's minutes over 5 lines ended the dashboard's team table at Iris and put her
    action items on the Dream Team card as fake bullets."""
    changed = copy.deepcopy(backlog)
    changed["team"]["log"].append({"date": "2026-10-14", "by": "iris", "item": "S00-P12",
                                   "did": "Minutes.\n- Juno: review S06-P08\n\n- Kai:\tfix L1 |  today\r\n"})
    flat = "S00-P12: Minutes. - Juno: review S06-P08 - Kai: fix L1 | today"
    card = next(c for c in ts.desired_board(changed, []).cards if c.key == ts.TEAM_KEY)
    assert "📝 **Iris**, Secretary: 2026-10-14 · " + flat in card.desc
    assert not [line for line in card.desc.splitlines() if line.startswith(("- Juno", "- Kai"))]
    assert len(members_section(card.desc)) == 7 + 15
    assert card.comments[-1] == "📝 Iris · Secretary (2026-10-14): " + flat
    assert not [c for c in card.comments if "\n" in c or "\t" in c]

    dashboard = ts.render_dashboard(changed).splitlines()
    start = dashboard.index(f"## {changed['team']['name']}") + 2
    table = dashboard[start:dashboard.index("", start)]
    members = changed["team"]["members"]
    assert len(table) == 2 + len(members) and all(line.startswith("| ") and line.endswith(" |") for line in table[2:])
    assert [line.split(" | ")[0] for line in table[2:]] == [f"| {m['emoji']} {m['name']}" for m in members]
    assert "| 📝 Iris | Secretary | 2026-10-14 · " + flat.replace("|", "/") + " |" in table
    assert ts.one_line(" a\n\n b\tc ") == "a b c"


def test_a_members_idle_days_must_be_a_positive_whole_number(backlog: dict[str, Any]) -> None:
    """S00-P12 review, should fix 1: a roster entry may set its own idle window (Orion: 7 days)."""
    message = "team: nova's idle_days must be a whole number of days, 1 or more"
    for bad in (0, -1, "7", 2.5, True, None):
        changed = copy.deepcopy(backlog)
        changed["team"]["members"][0]["idle_days"] = bad
        assert message in ts.validate(changed), bad
    changed["team"]["members"][0]["idle_days"] = 3
    assert message not in ts.validate(changed)
    assert next(m for m in backlog["team"]["members"] if m["id"] == "orion")["idle_days"] == 7


def test_team_entries_are_validated(backlog: dict[str, Any]) -> None:
    bad = copy.deepcopy(backlog)
    bad["team"]["members"].append(dict(bad["team"]["members"][0]))
    bad["team"]["log"].append({"date": "2026-10-12", "by": "nobody", "did": "x"})
    bad["team"]["log"].append({"date": "2026-10-12", "by": "kai", "item": "S99-P99", "did": "x"})
    bad["session_notes"].append({"date": "2026-10-12", "by": "ghost", "text": "x"})
    pkg = package(bad, "S06-P01")
    pkg["notes"] = [{"date": "2026-10-12", "from": "You", "by": "kai", "text": "mine"}]
    errors = "\n".join(ts.validate(bad))
    assert "duplicate member 'nova'" in errors
    assert "team.log entries need date, by (a member id) and did" in errors
    assert "unknown item 'S99-P99'" in errors
    assert "session note of 2026-10-12: by must be a team member id" in errors
    assert "S06-P01: by must be a team member id, and only on Claude's notes" in errors


def test_key_like_strings_in_comments_are_hidden_from_the_report() -> None:
    text = ts.mask_keys("Done alpha vantage ABCD1234EFGH5678 tiingo 0123456789abcdef0123456789abcdef01234567 ok")
    assert "ABCD1234EFGH5678" not in text and "0123456789abcdef" not in text
    assert text.count("[key hidden]") == 2 and text.startswith("Done alpha vantage")
    assert ts.mask_keys("S05-P06 runs on 2026-10-12 with LHX and NVDA") == "S05-P06 runs on 2026-10-12 with LHX and NVDA"


MADE_UP_KEY = "".join(f"{i:x}q" for i in range(16))  # a made-up key: 32 letters and digits, mixed


def test_a_key_after_an_underscore_is_hidden_too() -> None:
    """S00-P19: ``\\b`` counts "_" as a letter, so the body of a GitHub-style token (``ghp_`` and 36 letters and
    digits) was shown whole. Snake-case names stay as they are. Juno's S00-P19 review, N1: three edges had no test
    (her mutants T5, T6 and T7 passed every test): a "_" right after a key, the 14-character threshold, and a long
    word with no digit."""
    token = "ghp" + "_" + MADE_UP_KEY + "Ab3d"
    assert ts.mask_keys(f"use {token} for the push") == "use ghp_[key hidden] for the push"
    assert ts.mask_keys("TRELLO_TOKEN and live_trading in test_vh06_known_answer") == (
        "TRELLO_TOKEN and live_trading in test_vh06_known_answer")
    assert ts.mask_keys(f"{MADE_UP_KEY}_old and {MADE_UP_KEY}") == "[key hidden]_old and [key hidden]"  # T5: the end
    assert ts.mask_keys(MADE_UP_KEY[:13]) == MADE_UP_KEY[:13]  # T6: 13 letters and digits stay ...
    assert ts.mask_keys(MADE_UP_KEY[:14]) == "[key hidden]"  # ... and 14 are hidden
    words = "reconciliation and abcdefghijklmnopqrstuvwxyzABCDEFGHIJ need a digit to look like a key"  # T7
    assert ts.mask_keys(words) == words


@pytest.mark.parametrize("account", [
    "U1234567", "DU7654321",  # Juno's S00-P19 review, S2: a live and a paper id passed the mask
    "U123456", "U12345678", "DU12345",  # shorter and longer ids: 5 or more digits, as velocity/reporting/redact.py
    "F1234567", "DF1234567", "I1234567", "DI1234567",  # an advisor's and an introducing broker's, and their paper twins
    "du7654321", "u1234567",  # typed in lower case
])
def test_ibkr_account_ids_are_hidden_too(account: str) -> None:
    """S00-P20 (Juno's S00-P19 review, S2): "account U1234567 and paper DU7654321" reached the committed report as it
    was. An id glued to "_", letters or brackets is hidden too; only a digit before or after it stops a match. All
    the ids here are obvious fakes."""
    for text, shown in ((f"use {account} for paper", "use [key hidden] for paper"),
                        (f"positions_{account}.csv", "positions_[key hidden].csv"),
                        (f"acct{account}", "acct[key hidden]"),
                        (f"({account})", "([key hidden])"),
                        (f"{account}a", "[key hidden]a")):
        assert ts.mask_keys(text) == shown, text
    assert ts.mask_keys(ts.mask_keys(f"use {account}")) == "use [key hidden]"  # masking twice changes nothing


def test_a_long_id_inside_a_link_stays_hidden() -> None:
    """Juno's S00-P19 review, N4: a commit SHA or a Google Docs id in a link shows as "[key hidden]", so a cloud cycle
    cannot open the link. Not unmasking ids in links was decided in S00-P20: no rule on a link's shape tells an id
    from a key. Trello's API takes ``?key=…&token=…``, a bot token sits in the path of its link, a document shared
    with anyone who has the link opens by its id alone, and GitHub tokens were 40 hex digits, like a commit SHA,
    before 2021. Such an id stays hidden; if it matters, Piper asks the operator in a reply note (S00-P21; Juno's
    S00-P20 review, F1: no tool reads a card unmasked)."""
    sha = "".join(f"{i % 10}{'abcdef'[i % 6]}" for i in range(20))  # 40 hex digits, like a commit SHA
    for link in (f"https://github.com/peasub/velocity/commit/{sha}",
                 f"https://docs.google.com/document/d/1{MADE_UP_KEY}/edit",
                 f"https://api.trello.com/1/cards?key={MADE_UP_KEY}&token={MADE_UP_KEY * 2}",
                 f"https://api.telegram.org/bot123456789:{MADE_UP_KEY}/sendMessage"):
        masked = ts.mask_keys(link)
        assert "[key hidden]" in masked and MADE_UP_KEY[:10] not in masked and sha[:10] not in masked, link


def test_the_account_mask_keeps_the_plans_ids_dates_links_and_tickers() -> None:
    """S00-P20: what the report keeps showing. An account id needs 5 digits after its prefix, and a digit before the
    prefix stops a match, so the plan's ids, dates, short links and tickers stay as they are."""
    text = ("S00-P19, ADR-012 and GATE-A for SI2601 (2026-10-21, 2026-10-14T22:00:37.265Z) at "
            "https://trello.com/c/eksgmYfo on https://trello.com/b/tDdOy0Ng/velocity-bot; D18 caps $300,000 (D4); "
            "F and U fell 2% on I-95 news in the U.S.; DU…, DU1234, U1234 and 1U12345 stay; commit dbf7719")
    assert ts.mask_keys(text) == text


def test_report_hides_an_account_id_in_a_comment_and_an_inbox_card(backlog: dict[str, Any]) -> None:
    """S00-P20 (Juno's S00-P19 review, S2): her failure scenario. While the paper account is set up (S13), the operator
    comments "use DU1234567", and the next scheduled run commits the report. Obvious fake ids."""
    fake = FakeTrello()
    run_sync(fake, backlog)
    fake.add_card(ts.INBOX, "Paper is DU1234567", "live U7654321 later")
    fake.actions.append({"type": "commentCard", "date": "2026-10-21T09:00:00.000Z",
                         "memberCreator": {"fullName": "Operator"},
                         "data": {"text": "use DU1234567; live is u7654321", "card": {"name": "S13-P01 · x"}}})
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID, with_comments=True), ts.desired_board(backlog))
    assert "1234567" not in text and "7654321" not in text
    assert "- Paper is [key hidden] (https://trello.com/c/x) [NEW]: live [key hidden] later" in text
    assert "Operator on 'S13-P01 · x': use [key hidden]; live is [key hidden]" in text


def test_report_hides_keys_in_every_text_the_board_supplies(backlog: dict[str, Any]) -> None:
    """Juno's S00-P15 review, R2-3: the report hid keys in comments only. A key pasted into an Inbox card's name or
    description, or into the name of a card or list the operator added, reached planning/BOARD_REPORT.md, which is
    committed. The board's names of managed cards and the names in a comment line are board text too."""
    key = MADE_UP_KEY
    fake = FakeTrello()
    run_sync(fake, backlog)
    fake.add_card(ts.INBOX, f"Idea {key} name", f"Idea {key} text.")
    fake.add_list(f"List {key}")
    fake.add_card(f"List {key}", f"Loose {key} card")
    fake.add_card(ts.BACKLOG, f"Backlog {key} card")
    decision = next(d for d in backlog["decisions"] if d["status"] != "DONE")
    managed = fake.card(decision["id"])
    managed.update(name=f"Renamed {key} card", idList=next(x["id"] for x in fake.lists.values() if x["name"] == ts.DONE))
    fake.actions.append({"type": "commentCard", "date": "2026-10-12T09:00:00.000Z",
                         "memberCreator": {"fullName": f"Who {key}"},
                         "data": {"text": f"Comment {key} text", "card": {"name": f"On {key} card"}}})
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID, with_comments=True), ts.desired_board(backlog))
    assert key[:10] not in text
    for shown in ("- Idea [key hidden] name (https://trello.com/c/x) [NEW]: Idea [key hidden] text.",
                  "- Loose [key hidden] card in 'List [key hidden]'",
                  "- Backlog [key hidden] card in 'Backlog'",
                  "- Renamed [key hidden] card: on the board in 'Done'",
                  "Who [key hidden] on 'On [key hidden] card': Comment [key hidden] text"):
        assert shown in text, shown


def test_report_hides_a_key_before_it_cuts_a_long_description_or_comment(backlog: dict[str, Any]) -> None:
    """S00-P19: the report cuts a description at 300 characters and a comment at 500. Hiding after the cut would show
    the key's first 10 characters, too few to look like a key. Since S00-P20 the cut keeps the mark whole and ends in
    " … [cut]"."""
    key = MADE_UP_KEY
    fake = FakeTrello()
    run_sync(fake, backlog)
    fake.add_card(ts.INBOX, "Long idea", "word " * 58 + key + " tail")  # the key starts at 290
    fake.actions.append({"type": "commentCard", "date": "2026-10-12T09:00:00.000Z",
                         "memberCreator": {"fullName": "Operator"},
                         "data": {"text": "word " * 98 + key + " tail", "card": {"name": "D1 · x"}}})  # starts at 490
    lines = ts.report(ts.Board.from_api(fake, ts.BOARD_ID, with_comments=True), ts.desired_board(backlog)).splitlines()
    idea = next(line for line in lines if line.startswith("- Long idea"))
    comment = next(line for line in lines if "Operator on 'D1 · x'" in line)
    for line in (idea, comment):  # each cut lands inside "[key hidden]", none inside the key; the mark stays whole
        assert line.endswith("word [key hidden] … [cut]") and key[:10] not in line, line


def test_a_cut_comment_or_description_ends_with_a_mark_and_whole_shows_it_all(
        backlog: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
        tmp_path: Path) -> None:
    """Juno's S00-P19 review, S3: the report cut a comment at 500 characters and an Inbox description at 300 with no
    mark, and a cloud cycle records each comment word for word from planning/BOARD_REPORT.md. Her scenario: a
    600-character answer, "yes, but only if …", recorded as the whole answer. Now a cut text ends in " … [cut]" and
    its section says how to read it whole (--report --whole, keys still hidden). The committed report is written
    whole (--report-file, and --whole in board-report.yml), because a cloud cycle cannot read a card (Kai's code
    review)."""
    answer = "yes, but only if " + "the paper fills look right " * 22 + "and U7654321 stays out of it."
    idea = "build it " * 40 + "after S13"
    assert len(answer) > ts.COMMENT_SHOWN == 500 and len(idea) > ts.DESC_SHOWN == 300
    fake = FakeTrello()
    run_sync(fake, backlog)
    fake.add_card(ts.INBOX, "Long idea", idea)
    fake.actions.append({"type": "commentCard", "date": "2026-10-21T09:00:00.000Z",
                         "memberCreator": {"fullName": "Operator"}, "data": {"text": answer, "card": {"name": "D1 · x"}}})
    board = ts.Board.from_api(fake, ts.BOARD_ID, with_comments=True)
    lines = ts.report(board, ts.desired_board(backlog)).splitlines()
    cut = next(line for line in lines if "Operator on 'D1 · x'" in line)
    assert cut.endswith(answer[:500].rstrip() + " … [cut]") and "U7654321" not in cut
    assert next(line for line in lines if line.startswith("- Long idea")).endswith(idea[:300].rstrip() + " … [cut]")
    notes = [line for line in lines if line.startswith("Cut here (1): ")]
    assert len(notes) == 2 and all("`scripts/trello_sync.py --report --whole`" in line for line in notes)
    assert lines[lines.index(notes[1]) - 1].startswith("## New comments (")  # under its section's heading
    assert notes[1].endswith("before you record it, and keep comments_read_through before it.")
    whole = ts.report(board, ts.desired_board(backlog), whole=True)
    assert "[cut]" not in whole and "Cut here" not in whole and f": {idea}" in whole
    assert ts.mask_keys(answer) in whole and "and [key hidden] stays out of it." in whole
    # text at the limit is not cut; a cut never splits a mark, and a mark that ends the text leaves nothing to cut
    assert ts.board_text("x" * 500, 500) == "x" * 500
    assert ts.board_text("w " * 249 + MADE_UP_KEY + " more", 500) == "w " * 249 + "[key hidden] … [cut]"
    assert ts.board_text("w " * 249 + MADE_UP_KEY, 500) == "w " * 249 + "[key hidden]"
    serve(monkeypatch, fake)
    # --all: the repo's comments_read_through moves on, and the fake comment must stay in view (Kai's code review)
    assert ts.main(["--report", "--all", "--whole"]) == 0
    out = capsys.readouterr().out
    assert "and [key hidden] stays out of it." in out and "[cut]" not in out
    assert ts.main(["--report", "--all"]) == 0 and "… [cut]" in capsys.readouterr().out
    written = tmp_path / "BOARD_REPORT.md"
    assert ts.main(["--report", "--all", "--report-file", str(written)]) == 0
    assert "and [key hidden] stays out of it." in written.read_text(encoding="utf-8") and "[cut]" not in written.read_text(
        encoding="utf-8") and "[cut]" not in capsys.readouterr().out
    workflow = (ROOT / ".github" / "workflows" / "board-report.yml").read_text(encoding="utf-8")
    assert "python scripts/trello_sync.py --report --whole\n" in workflow


def test_a_cut_right_after_a_space_leaves_one_space_before_the_mark() -> None:
    """Juno's S00-P20 review, n4: no test cut a text right after a space, so dropping the ``rstrip()`` before the cut
    mark passed every test (two spaces before "…"). Board text has its spaces collapsed first, so a double space could
    only come from the cut."""
    assert ts.board_text("word " * 120, 500) == "word " * 99 + "word … [cut]"


def test_the_sync_log_hides_keys_and_account_ids_in_board_text(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Juno's S00-P19 review, S1: the sync's change log quoted board text as the board holds it, and --verify prints
    it into every local session's start context (--apply into the Actions log). An item the operator typed twice into
    a managed checklist, and the board's name of a managed card whose id left the plan, are board text."""
    backlog = ts.load_backlog()  # --verify reads the repo's plan, so the fake board mirrors that exact plan
    fake = FakeTrello()
    run_sync(fake, backlog)
    pkg = next(p for s in backlog["sprints"] if s["detail"] == "package" for p in s["packages"])
    tasks = next(c for c in fake.checklists.values()
                 if c["idCard"] == fake.card(pkg["id"])["id"] and c["name"] == ts.CHECKLIST_TASKS)
    typed = f"my token {MADE_UP_KEY} for DU1234567"  # an obvious fake account id
    tasks["checkItems"] += [{"id": f"it99999{i}", "name": typed, "state": "incomplete", "pos": 99999.0 + i}
                            for i in (1, 2)]
    fake.add_card(ts.BACKLOG, f"Old card {MADE_UP_KEY} U7654321", "velocity-id: S99-P99\n")
    log = ts.sync(ts.Board.from_api(fake, ts.BOARD_ID), ts.desired_board(backlog), ts.Writer(None, dry_run=True))
    hidden = "my token [key hidden] for [key hidden]"
    assert log == [f"{pkg['id']}: remove repeated item '{hidden}'", f"{pkg['id']}: remove item '{hidden}'",
                   "archive 'Old card [key hidden] [key hidden]' (no longer in the backlog)"]
    serve(monkeypatch, fake)
    assert ts.main(["--verify"]) == 3
    out = capsys.readouterr().out
    assert f"  {pkg['id']}: remove item '{hidden}'" in out and "  archive 'Old card [key hidden] [key hidden]'" in out
    assert MADE_UP_KEY[:10] not in out and "1234567" not in out and "7654321" not in out


def test_pm_report_counts_sprints_packages_activity_and_stuck_items(backlog: dict[str, Any]) -> None:
    """S00-P11: the project manager's report on the Dream Team card and SPRINT_DASHBOARD.md."""
    changed = copy.deepcopy(backlog)
    changed["team"]["log"] = [{"date": "2026-10-12", "by": "kai", "did": "a"},
                              {"date": "2026-10-12", "by": "kai", "did": "b"},
                              {"date": "2026-10-12", "by": "vera", "did": "c"}]
    report = ts.pm_report(changed)
    activity = dict(report.activity)
    assert (activity["Kai"], activity["Vera"], activity["Juno"]) == (2, 1, 0)
    assert list(activity) == [m["name"] for m in changed["team"]["members"]]  # roster order, everyone listed
    planned = [p for s in changed["sprints"] if s["detail"] == "package" for p in s["packages"]]
    assert report.packages_done == sum(p["status"] == "DONE" for p in planned)
    assert report.packages_total == sum(p["status"] != "DEFERRED" for p in planned)
    assert report.sprints_total == len(changed["sprints"])
    assert report.sprints_done == sum(ts.sprint_status(s)[0] == "DONE" for s in changed["sprints"])
    assert [i.id for i in report.blocked] == [p["id"] for p in planned if p["status"] == "BLOCKED"]
    assert len(report.waiting) == len(ts.desired_board(changed).waiting)  # the board's "Needs you" rule

    pkg = package(changed, "S06-P01")
    pkg.update(status="BLOCKED", blocked_reason="Waits for the data layer.")
    pkg["notes"] = [{"date": "2026-10-12", "from": "Claude", "needs_reply": True, "text": "Go ahead?"}]
    report = ts.pm_report(changed)
    blocked = next(i for i in report.blocked if i.id == "S06-P01")
    assert (blocked.owner, blocked.why) == (pkg["owner"], "Waits for the data layer")
    assert any(i.id == "S06-P01" and i.why == "asked 2026-10-12" for i in report.waiting)

    card = next(c for c in ts.desired_board(changed).cards if c.key == ts.TEAM_KEY)
    assert card.desc.startswith("**Project manager's report**")
    assert f"- **Done:** {report.sprints_done} of {report.sprints_total} sprints" in card.desc
    assert "Kai 2 · " in card.desc and "S06-P01 (" in card.desc
    assert "blocker meeting led by Nova" in card.desc
    dashboard = ts.render_dashboard(changed)
    assert "## Project manager's report" in dashboard and "Waits for the data layer" in dashboard


def test_pm_report_on_an_empty_plan_says_so() -> None:
    lines = ts.pm_report_lines(ts.pm_report({"sprints": [], "team": {"members": [], "log": []}}))
    assert lines[0] == "- **Done:** 0 of 0 sprints · 0 of 0 planned packages (no sprint split into packages yet)"
    assert lines[1].endswith("no team yet")
    assert lines[2:] == ["- **Blocked (0):** nothing", "- **Waiting on you (0):** nothing"]


def test_acceptance_entries_may_be_ticked_objects(backlog: dict[str, Any]) -> None:
    """--check accepts {"t", "done"} acceptance entries, so the board must render them too (CI broke on 82bf2c9)."""
    pkg = next(p for s in backlog["sprints"] for p in s["packages"]
               if isinstance(p, dict) and p["status"] != "DONE")
    pkg["acceptance"] = [{"t": "ticked one", "done": True}, "open one"]
    assert ts.validate(backlog) == []
    card = next(c for c in ts.desired_board(backlog).cards if c.key == pkg["id"])
    assert card.checklists[ts.CHECKLIST_ACCEPTANCE] == [("ticked one", True), ("open one", False)]


# --------------------------------------------------------------------------- breakthroughs (S00-P14)


TODAY = dt.datetime.now(dt.timezone.utc).date()  # the real plan's newest notes and team.log lines are not after it
TOMORROW = TODAY + dt.timedelta(days=1)


def breakthrough(**change: Any) -> dict[str, Any]:
    """A valid entry with the given fields changed; a field set to None is left out."""
    entry = {"date": "2026-10-13", "by": "quinn", "label": "PROVEN", "source": "AGENTS.md#non-negotiable-rules",
             "finding": "A finding with its evidence in the repo.", "meaning": "What it means."}
    entry.update(change)
    return {k: v for k, v in entry.items() if v is not None}


def test_breakthroughs_are_validated_with_clear_errors(backlog: dict[str, Any]) -> None:
    """--check: fields present, a known label and member, a real date not after today (UTC), a short finding, and a
    source file git tracks in the repo (optionally #anchor or :line, within the file)."""
    good = copy.deepcopy(backlog)
    good["breakthroughs"] = [breakthrough(), breakthrough(finding="Another one.", source="docs/TEAM.md:1"),
                             breakthrough(finding="Dated today.", date=TODAY.isoformat(), label="UNVERIFIED")]
    assert ts.validate(good, today=TODAY) == []

    untracked = "is not a file tracked in the repo (check the spelling and letter case; a new file needs git add)"
    cases = {
        "breakthrough 1: missing finding, label (each a non-empty text)": breakthrough(finding=None, label="  "),
        "breakthrough 1: unknown field(s) lable; allowed: date, by, meaning, finding, label, source": breakthrough(lable="x"),
        "breakthrough 1: label 'TRUE' is not one of PROVEN, INFERRED, PROPOSED, UNVERIFIED": breakthrough(label="TRUE"),
        "breakthrough 1: by 'ghost' is not a team member id": breakthrough(by="ghost"),
        "breakthrough 1: date is not a real date: '2026-02-30'": breakthrough(date="2026-02-30"),
        "breakthrough 1: date must be YYYY-MM-DD, got '14 Oct 2026'": breakthrough(date="14 Oct 2026"),
        f"breakthrough 1: date {TOMORROW} is in the future (today is {TODAY}, UTC)": breakthrough(date=str(TOMORROW)),
        f"breakthrough 1: source 'docs/NOPE.md' {untracked}": breakthrough(source="docs/NOPE.md"),
        f"breakthrough 1: source 'docs/team.md' {untracked}": breakthrough(source="docs/team.md"),  # macOS: on disk
        f"breakthrough 1: source 'docs' {untracked}": breakthrough(source="docs"),
        "breakthrough 1: source '../AGENTS.md' must be a path inside the repo (relative, no '..')":
            breakthrough(source="../AGENTS.md"),
        "breakthrough 1: source '/etc/hosts' must be a path inside the repo (relative, no '..')":
            breakthrough(source="/etc/hosts"),
        "breakthrough 1: source 'AGENTS.md:0' must be a repo path, optionally with #anchor or :line":
            breakthrough(source="AGENTS.md:0"),
        "breakthrough 1: source 'AGENTS.md#' must be a repo path, optionally with #anchor or :line":
            breakthrough(source="AGENTS.md#"),
        f"breakthrough 1: source has {9 + ts.MAX_SOURCE} characters (at most {ts.MAX_SOURCE})":
            breakthrough(source="AGENTS.md" + "#" * ts.MAX_SOURCE),
        "breakthrough 1: must be an object with date, by, meaning, finding, label, source": "just text",
        "breakthrough 1: missing meaning (each a non-empty text)": breakthrough(meaning=None),
        f"breakthrough 1: meaning has {ts.MAX_MEANING + 1} characters; say it in one plain sentence (at most "
        f"{ts.MAX_MEANING})": breakthrough(meaning="m" * (ts.MAX_MEANING + 1)),
    }
    for message, entry in cases.items():
        broken = copy.deepcopy(backlog)
        broken["breakthroughs"] = [entry]
        assert message in ts.validate(broken, today=TODAY), (message, ts.validate(broken, today=TODAY))

    lines = (ROOT / "AGENTS.md").read_text(encoding="utf-8").count("\n")
    broken["breakthroughs"] = [breakthrough(source=f"AGENTS.md:{lines}"), breakthrough(source=f"AGENTS.md:{lines + 1}"),
                               breakthrough(finding="x " * 200),
                               breakthrough(finding=" A finding with its evidence\nin the repo. ")]
    errors = ts.validate(broken, today=TODAY)
    assert not [e for e in errors if e.startswith("breakthrough 1:")], "the last line is a valid source"
    assert f"breakthrough 2: source line {lines + 1} is past the end of AGENTS.md ({lines} lines)" in errors
    assert f"breakthrough 3: finding has 399 characters; keep it to one or two short sentences (at most " \
           f"{ts.MAX_FINDING})" in errors
    assert "breakthrough 4: repeats an earlier finding" in errors
    broken["breakthroughs"] = {"date": "2026-10-13"}
    assert "breakthroughs must be a list" in ts.validate(broken, today=TODAY)


def test_only_check_tests_the_sources_so_a_moved_document_never_stops_the_board(
        backlog: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = copy.deepcopy(backlog)
    broken["breakthroughs"] = [breakthrough(source="docs/RENAMED.md:3")]
    assert ts.validate(broken, root=None) == [], "--report, --verify, --dry-run and --apply skip the source check"
    path = tmp_path / "backlog.json"
    path.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
    dashboard = tmp_path / "dashboard.md"
    assert ts.main(["--dashboard", "--backlog", str(path), "--dashboard-path", str(dashboard)]) == 0
    capsys.readouterr()
    assert ts.main(["--check", "--backlog", str(path), "--dashboard-path", str(dashboard)]) == 1
    err = capsys.readouterr().err
    assert "planning/backlog.json is invalid" in err and "source 'docs/RENAMED.md' is not a file tracked" in err
    broken["breakthroughs"] = [breakthrough(label="CERTAIN")]
    assert any("label 'CERTAIN' is not one of" in e for e in ts.validate(broken, root=None))


def test_a_source_must_be_tracked_by_git(tmp_path: Path) -> None:
    """A file on disk that git does not track (a new report not yet added, data/, .env) is not evidence in the repo:
    CI would not see it. Without git, --check fails closed (Juno, S00-P14 review)."""
    if not shutil.which("git"):
        pytest.skip("git not available")
    (tmp_path / "kept.md").write_text("one\ntwo\n", encoding="utf-8")
    (tmp_path / "loose.md").write_text("x\n", encoding="utf-8")
    plan = {"breakthroughs": [breakthrough(source="kept.md:2", finding="a"), breakthrough(source="loose.md", finding="b")]}
    errors: list[str] = []
    ts.check_breakthroughs(plan, {"quinn"}, errors, TODAY, tmp_path)  # not a git work tree: fails closed
    assert len(errors) == 1 and errors[0].startswith("breakthroughs: git could not list the tracked files")
    errors.clear()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "kept.md"], check=True)
    ts.check_breakthroughs(plan, {"quinn"}, errors, TODAY, tmp_path)
    assert errors == ["breakthrough 2: source 'loose.md' is not a file tracked in the repo (check the spelling and "
                      "letter case; a new file needs git add)"]


def test_the_repo_breakthroughs_are_seeded_and_on_the_card() -> None:
    plan = ts.load_backlog()
    assert len(plan["breakthroughs"]) >= 3, "S00-P14 seeds past findings that have written evidence"
    card = next(c for c in ts.desired_board(plan, []).cards if c.key == ts.BREAKTHROUGHS_KEY)
    assert all(b["finding"] in card.desc for b in plan["breakthroughs"][-ts.BREAKTHROUGHS_SHOWN:])


def test_breakthroughs_get_their_own_card_in_notes_from_claude(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    changed["breakthroughs"] = [
        breakthrough(date="2026-10-12", by="rowan", finding="Older finding."),
        breakthrough(date="2026-10-14", by="sage", label="INFERRED", finding="Newest finding.",
                     source="docs/TEAM.md:1"),
        breakthrough(date="2026-10-12", by="kai", finding="Same day, added later.\nOn two lines."),
    ]
    assert ts.validate(changed) == []
    desired = ts.desired_board(changed, [])
    card = next(c for c in desired.cards if c.key == ts.BREAKTHROUGHS_KEY)
    assert [c.key for c in desired.cards if c.list_name == ts.NOTES] == [ts.NOTES_KEY, ts.BREAKTHROUGHS_KEY,
                                                                         ts.TEAM_KEY]
    assert card.name == "Breakthroughs (2026-10-14)" and card.labels == [] and card.due == ""
    assert ts.ID_LINE.search(card.desc).group(1) == ts.BREAKTHROUGHS_KEY
    bullets = [line for line in card.desc.splitlines() if line.startswith("- **")]
    assert bullets == [  # the label and the plain meaning first (operator, 2026-10-14; S00-P17; Juno's review, F3)
        "- **2026-10-14** · Sage · INFERRED: What it means. (Newest finding. Source: `docs/TEAM.md:1`)",
        "- **2026-10-12** · Kai · PROVEN: What it means. (Same day, added later. On two lines. "
        "Source: `AGENTS.md#non-negotiable-rules`)",
        "- **2026-10-12** · Rowan · PROVEN: What it means. (Older finding. Source: `AGENTS.md#non-negotiable-rules`)",
    ]
    assert card.comments[0] == ("📐 Rowan · Architect (2026-10-12): Breakthrough: PROVEN: What it means. (Older "
                                "finding. Source: `AGENTS.md#non-negotiable-rules`)")
    assert card.comments[-1].startswith("🔎 Sage · Researcher (2026-10-14): Breakthrough: INFERRED: What it means. "
                                        "(Newest finding.")

    fake = FakeTrello()
    plain = copy.deepcopy(backlog)
    plain.pop("breakthroughs", None)
    run_sync(fake, plain)
    mine = fake.add_card(ts.NOTES, "Pouria Notes", "the operator's own card")
    before = copy.deepcopy(mine)
    fake.writes.clear()
    log = run_sync(fake, changed)
    on_board = fake.card(ts.BREAKTHROUGHS_KEY)
    assert fake.list_name(on_board) == ts.NOTES and on_board["name"] == "Breakthroughs (2026-10-14)"
    in_notes = sorted((c for c in fake.cards.values() if fake.list_name(c) == ts.NOTES), key=lambda c: c["pos"])
    assert [m.group(1) for c in in_notes if (m := ts.ID_LINE.search(c["desc"]))] == \
        [ts.NOTES_KEY, ts.BREAKTHROUGHS_KEY, ts.TEAM_KEY]
    posted = [a["data"]["text"] for a in fake.actions if a["data"]["card"]["id"] == on_board["id"]]
    assert posted == card.comments
    assert mine == before, "the operator's card in 'Notes from Claude' is never touched"
    assert not [line for line in log if "Pouria Notes" in line]
    fake.writes.clear()
    assert run_sync(fake, changed) == [] and fake.writes == []
    text = ts.report(ts.Board.from_api(fake, ts.BOARD_ID), ts.desired_board(changed), None)
    assert "## New comments (0)" in text, "the members' own breakthrough comments are not read back as the operator's"

    changed["breakthroughs"] = []
    run_sync(fake, changed)
    assert fake.card(ts.BREAKTHROUGHS_KEY)["closed"] is True and mine == before


def test_a_long_breakthroughs_list_points_to_the_backlog_and_fits_on_the_card(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    longest_source = "AGENTS.md:10" + ",1" * ((ts.MAX_SOURCE - len("AGENTS.md:10")) // 2)  # anchors are checked now
    assert len(longest_source) == ts.MAX_SOURCE
    changed["breakthroughs"] = [breakthrough(date=f"2026-09-{i:02d}", source=longest_source,
                                             finding=f"{i:02d}" + "f" * (ts.MAX_FINDING - 2),
                                             meaning=f"{i:02d}" + "m" * (ts.MAX_MEANING - 2))
                                for i in range(1, ts.BREAKTHROUGHS_SHOWN + 3)]
    assert ts.validate(changed, today=TODAY) == []
    card = next(c for c in ts.desired_board(changed).cards if c.key == ts.BREAKTHROUGHS_KEY)
    shown = [line for line in card.desc.splitlines() if line.startswith("- **")]
    assert len(shown) == len(card.comments) == ts.BREAKTHROUGHS_SHOWN
    assert shown[0].startswith(f"- **2026-09-{ts.BREAKTHROUGHS_SHOWN + 2:02d}**") and "- **2026-09-02**" not in card.desc
    assert "… and 2 older in `planning/backlog.json`." in card.desc
    assert len(card.desc) < ts.MAX_TEXT and max(map(len, card.comments)) < ts.MAX_TEXT


def test_dashboard_has_a_short_breakthroughs_section(backlog: dict[str, Any]) -> None:
    changed = copy.deepcopy(backlog)
    changed["breakthroughs"] = [breakthrough(finding=f"Finding {i}.", date=f"2026-10-0{i}") for i in range(1, 8)]
    lines = ts.render_dashboard(changed).splitlines()
    start = lines.index("## Breakthroughs")
    assert lines.index("## Latest session notes") < start < lines.index("## Project manager's report")
    assert "(5 of 7; see the board's 'Breakthroughs' card" in lines[start + 2]
    section = lines[start + 4:lines.index("", start + 4)]
    assert section == [f"- **2026-10-0{i}** · Quinn · PROVEN: What it means. (Finding {i}. Source: "
                       "`AGENTS.md#non-negotiable-rules`)"
                       for i in (7, 6, 5, 4, 3)]
    changed["breakthroughs"] = []
    assert "## Breakthroughs" not in ts.render_dashboard(changed)


# --------------------------------------------------------------------------- S00-P15 (Juno's S00-P13 and S00-P14 reviews)


def test_a_source_anchor_must_be_a_heading_of_the_markdown_file(backlog: dict[str, Any]) -> None:
    """S00-P14 review, item 4: an anchor was never checked, so "AGENTS.md#no-such-heading-anywhere" passed."""
    changed = copy.deepcopy(backlog)
    changed["breakthroughs"] = [breakthrough(source="AGENTS.md#git-and-github"),
                                breakthrough(source="docs/TEAM.md#definition-of-done", finding="Two.")]
    assert ts.validate(changed, today=TODAY) == []
    cases = {
        "AGENTS.md#no-such-heading-anywhere": "breakthrough 1: source anchor #no-such-heading-anywhere is not a "
        "heading in AGENTS.md (GitHub's anchor of a '#' heading: its text in lower case, punctuation dropped, spaces "
        "as hyphens)",
        "AGENTS.md#Git-and-GitHub": "breakthrough 1: source anchor #Git-and-GitHub is not a heading in AGENTS.md",
        "scripts/trello_sync.py#main": "breakthrough 1: source anchor #main needs a Markdown file; cite :lines instead",
    }
    for source, message in cases.items():
        changed["breakthroughs"] = [breakthrough(source=source)]
        errors = ts.validate(changed, today=TODAY)
        assert len(errors) == 1 and errors[0].startswith(message), (source, errors)


def test_heading_anchors_follow_githubs_rules() -> None:
    text = "\n".join([
        "# Review: S00-P13 (team queue)", "## What checks out (PROVEN)", "## What checks out (PROVEN)",
        "### `--check` and [the board](https://trello.com) ###", "## 🔧 Kai · Senior developer", "#not-a-heading",
        "```", "# inside a fence", "```", "    # indented code", "~~~python", "## also fenced", "~~~", "##",
        "````markdown", "```bash", "# a fenced example", "```", "## still fenced", "````", "## After the fences",
        "```python", "# a comment", "```python", "# still code: an info string never closes a fence", "```",
        "Underlined", "=========="])
    assert ts.heading_anchors(text) == {"review-s00-p13-team-queue", "what-checks-out-proven",
                                        "what-checks-out-proven-1", "--check-and-the-board", "-kai--senior-developer",
                                        "", "after-the-fences"}


def test_a_source_may_cite_line_ranges_and_lists(backlog: dict[str, Any]) -> None:
    """Juno's S00-P14 review, item 4: point each entry at the lines that hold its numbers, e.g. ":21-23 and :32"."""
    lines = (ROOT / "AGENTS.md").read_text(encoding="utf-8").count("\n")
    changed = copy.deepcopy(backlog)
    changed["breakthroughs"] = [breakthrough(source="AGENTS.md:21-23,32"),
                                breakthrough(source=f"AGENTS.md:1-{lines}", finding="Two.")]
    assert ts.validate(changed, today=TODAY) == []
    cases = {f"AGENTS.md:5-{lines + 1}": f"breakthrough 1: source line {lines + 1} is past the end of AGENTS.md "
                                         f"({lines} lines)",
             "AGENTS.md:8-3": "breakthrough 1: source lines 8-3 run backwards",
             "AGENTS.md:3,": "breakthrough 1: source 'AGENTS.md:3,' must be a repo path",
             "AGENTS.md:0-3": "breakthrough 1: source 'AGENTS.md:0-3' must be a repo path"}
    for source, message in cases.items():
        changed["breakthroughs"] = [breakthrough(source=source)]
        errors = ts.validate(changed, today=TODAY)
        assert len(errors) == 1 and errors[0].startswith(message), (source, errors)


def test_the_repo_breakthroughs_cite_the_lines_that_hold_their_evidence() -> None:
    """Juno's S00-P14 review, item 4 and nit 7: entries 2 and 4 cited section headings, not their evidence lines."""
    sources = [b["source"] for b in ts.load_backlog()["breakthroughs"][:4]]
    assert sources[1] == "docs/research/engine_spike/README.md:21-23,32"
    assert sources[3] == "docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38"


def test_the_last_line_counts_without_a_trailing_newline(tmp_path: Path) -> None:
    """S00-P14 review, nit 6: a mutant that dropped the count of a last line with no newline survived every test."""
    if not shutil.which("git"):
        pytest.skip("git not available")
    (tmp_path / "short.md").write_text("one\ntwo", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "short.md"], check=True)
    errors: list[str] = []
    plan = {"breakthroughs": [breakthrough(source="short.md:2", finding="a"),
                              breakthrough(source="short.md:1-2", finding="b"),
                              breakthrough(source="short.md:3", finding="c")]}
    ts.check_breakthroughs(plan, {"quinn"}, errors, TODAY, tmp_path)
    assert errors == ["breakthrough 3: source line 3 is past the end of short.md (2 lines)"]


def test_today_defaults_to_the_utc_date(backlog: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """S00-P14 review, nit 6: a mutant that took the local date for `today` survived every test. Here the clock is
    23:30 UTC on 2030-01-01, while the machine's local date is already 2030-01-02."""
    instant = dt.datetime(2030, 1, 1, 23, 30, tzinfo=dt.timezone.utc)

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:  # type: ignore[override]
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None) + dt.timedelta(hours=10)

    class Calendar(dt.date):
        @classmethod
        def today(cls) -> dt.date:  # type: ignore[override]
            return dt.date(2030, 1, 2)

    monkeypatch.setattr(ts, "dt", type("dt", (), {"datetime": Clock, "date": Calendar, "timezone": dt.timezone,
                                                  "timedelta": dt.timedelta}))
    changed = copy.deepcopy(backlog)
    changed["breakthroughs"] = [breakthrough(date="2030-01-01")]
    assert ts.validate(changed, root=None) == []
    changed["breakthroughs"] = [breakthrough(date="2030-01-02")]
    assert ts.validate(changed, root=None) == [
        "breakthrough 1: date 2030-01-02 is in the future (today is 2030-01-01, UTC)"]


def test_notes_and_log_lines_dated_in_the_future_are_rejected(backlog: dict[str, Any]) -> None:
    """F8: a note and a team.log line dated 2027-01-01 passed --check, and the review's wait showed "0 days"."""
    changed = copy.deepcopy(backlog)
    pkg = package(changed, "S06-P01")
    pkg["notes"] = [{"date": str(TODAY), "from": "Claude", "by": "remy", "needs_reply": False, "text": "Today."},
                    {"date": str(TOMORROW), "from": "Claude", "by": "remy", "needs_reply": False, "text": "Later."}]
    changed["team"]["log"].append({"date": str(TOMORROW), "by": "remy", "item": "S06-P01", "did": "x"})
    changed["session_notes"].append({"date": str(TOMORROW), "by": "nova", "text": "x"})
    assert ts.validate(changed, today=TODAY) == [
        f"team.log: remy's line of {TOMORROW} is dated in the future (today is {TODAY}, UTC)",
        f"S06-P01: note of {TOMORROW} is dated in the future (today is {TODAY}, UTC)",
        f"session note of {TOMORROW} is dated in the future (today is {TODAY}, UTC)"]
    assert ts.validate(changed, today=TOMORROW) == []


def test_owner_parts_must_be_roster_names(backlog: dict[str, Any]) -> None:
    """F5: owners joined by "and", "," or "&" hid their builders from claim, the idle check and the review wait."""
    changed = copy.deepcopy(backlog)
    pkg = package(changed, "S06-P01")
    for owner in ("Quinn (quant) + Operator", "AI dev + Operator", "Rowan (architect) + Kai (senior developer)",
                  "KAI", "Juno (reviewer)"):
        pkg["owner"] = owner
        assert ts.validate(changed, today=TODAY) == [], owner
    for owner, bad in (("Rowan and Kai", ["Rowan and Kai"]),
                       ("Rowan (architect), Kai (senior developer)", ["Rowan (architect), Kai (senior developer)"]),
                       ("Rowan & Kai", ["Rowan & Kai"]), ("Kai + ", [""]), ("Kai (dev) + Bob (intern)", ["Bob (intern)"]),
                       ("the team", ["the team"])):
        pkg["owner"] = owner
        assert ts.validate(changed, today=TODAY) == [
            f"S06-P01: owner part {part!r} is not a team member's name, Operator or AI dev; write each owner as "
            "'Name' or 'Name (role)' and join them with ' + '" for part in bad], owner


def test_a_package_in_review_records_when_it_moved_there(backlog: dict[str, Any]) -> None:
    """F1: the review wait was a hint from the builders' latest note. The plan now records the UTC date of each move
    to REVIEW (``review_since``), --check requires it while the package is in REVIEW and refuses it otherwise (so a
    package back in REVIEW after a failed review gets a fresh date)."""
    changed = copy.deepcopy(backlog)
    pkg = package(changed, "S06-P01")
    pkg.pop("review_since", None)
    pkg["status"] = "REVIEW"
    assert ts.validate(changed, today=TODAY) == [
        "S06-P01: a package in REVIEW needs review_since, the UTC date (YYYY-MM-DD) it moved to REVIEW"]
    for since, error in ((str(TODAY), None), ("2026-10-12", None),
                         ("12 Oct", "S06-P01: review_since must be YYYY-MM-DD, got '12 Oct'"),
                         ("2026-02-30", "S06-P01: review_since is not a real date: '2026-02-30'"),
                         (str(TOMORROW), f"S06-P01: review_since {TOMORROW} is in the future (today is {TODAY}, UTC)")):
        pkg["review_since"] = since
        assert ts.validate(changed, today=TODAY) == ([error] if error else []), since
    pkg.update(status="DONE", review_since="2026-10-12")
    assert ts.validate(changed, today=TODAY) == [
        "S06-P01: review_since belongs to a package in REVIEW only; remove it when the package leaves REVIEW"]
    real = ts.load_backlog()
    assert all(p.get("review_since") for s in real["sprints"] if s["detail"] == "package" for p in s["packages"]
               if p["status"] == "REVIEW")


def fake_git(answers: dict[str, str], fail: str = ""):
    """A stand-in for subprocess.run that answers git sub-commands by their first word(s)."""
    def run(cmd, **_):
        key = " ".join(cmd[3:5])
        rc = 1 if fail and key.startswith(fail) else 0
        out = next((v for k, v in answers.items() if key.startswith(k)), "")
        return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="boom" if rc else "")
    return run


def test_a_local_apply_runs_only_from_a_pushed_main(monkeypatch) -> None:
    """Juno's S00-P16 review: an --apply from a stale checkout moved finished cards back to Review."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    ok = {"rev-parse --abbrev-ref": "main", "status --porcelain": "", "fetch -q": "", "rev-parse HEAD": "abc",
          "rev-parse origin/main": "abc"}
    assert ts.stale_checkout(fake_git(ok)) is None
    assert "not on main" in ts.stale_checkout(fake_git({**ok, "rev-parse --abbrev-ref": "wip/x"}))
    assert "uncommitted" in ts.stale_checkout(fake_git({**ok, "status --porcelain": " M planning/backlog.json"}))
    assert "origin/main" in ts.stale_checkout(fake_git({**ok, "rev-parse origin/main": "def"}))
    assert "could not confirm" in ts.stale_checkout(fake_git(ok, fail="fetch"))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert ts.stale_checkout(fake_git({**ok, "rev-parse --abbrev-ref": "wip/x"})) is None


# --------------------------------------------------------------------------- gate verdicts (S00-P25)


def gate_with(backlog: dict[str, Any], gid: str, **change: Any) -> dict[str, Any]:
    """A copy of the plan with gate ``gid`` changed; a field set to None is removed."""
    changed = copy.deepcopy(backlog)
    gate = next(g for g in changed["gates"] if g["id"] == gid)
    gate.update(change)
    for k in [k for k, v in gate.items() if v is None]:
        del gate[k]
    return changed


def go(by: str = "juno", result: str = "GO", date: str = "2026-10-20") -> dict[str, str]:
    return {"result": result, "date": date, "by": by, "source": "AGENTS.md"}


def sprint_done(backlog: dict[str, Any], sid: str, finished: str | None = "2026-10-19") -> dict[str, Any]:
    """A copy of the plan with epic sprint ``sid`` DONE on ``finished``, having started 2026-10-01 (None: no finished day
    recorded, and the start left as planned)."""
    changed = copy.deepcopy(backlog)
    sprint = next(s for s in changed["sprints"] if s["id"] == sid)
    sprint["status"] = "DONE"
    if finished:
        sprint.update(finished=finished, start="2026-10-01")
    return changed


YOU = {"date": "2026-10-20", "from": "You", "text": "go"}  # the operator's words, as a session records them
ASK = {"date": "2026-10-19", "from": "Claude", "by": "nova", "needs_reply": True, "text": "Do you say GO on this gate?"}
REFUSED = "{}: its GO is the operator's own decision: it needs "
NO_NOTE = ("a note marked as the operator's ('from': 'You', with words in it) on the gate, dated the verdict's day "
           "(Juno's review reads the words)")
NO_QUESTION = ("the operator's latest note to answer a Claude note on the gate that has needs_reply true, comes "
               "before it in the notes and is dated on or before it, the team's question (Juno's review reads the "
               "words)")
BAD_YOU = ("every note marked as the operator's ('from': 'You') on the gate to have words in it and a real day, "
           "YYYY-MM-DD (--check names the note)")
NO_WORDS = "GATE-D: each note needs from and text"
BAD_DAY = "GATE-D: note date must be a real day, YYYY-MM-DD"


def not_latest(verdict_day: str, latest: str) -> str:
    return (f"the operator's latest note on the gate to be dated {verdict_day}, the verdict's day (it is dated "
            f"{latest}; a later word forces a re-dated verdict)")


def go_errors(plan: dict[str, Any], gid: str, notes: list[Any], by: str = "operator", date: str = "2026-10-20",
              ) -> list[str]:
    """What --check says about ``gid`` made DONE with a GO by ``by`` on ``date`` and these notes."""
    changed = gate_with(plan, gid, status="DONE", verdict=go(by=by, date=date), notes=notes)
    return [e for e in ts.validate(changed, today=TODAY) if e.startswith(gid)]


def go_passes(plan: dict[str, Any], gid: str, notes: list[Any], date: str = "2026-10-20") -> bool:
    """Whether the board, the queue and the dashboard (``gate_passed``) read ``gid`` as passed with the operator's GO."""
    changed = gate_with(plan, gid, status="DONE", verdict=go(by="operator", date=date), notes=notes)
    gate = next(g for g in changed["gates"] if g["id"] == gid)
    return ts.gate_passed(gate, ts.done_sprints(changed["sprints"]))


def test_a_gate_is_done_only_with_a_recorded_go(backlog: dict[str, Any]) -> None:
    """Juno's S04-P11 review, round 2: --check refuses a DONE gate without a GO, and a NO-GO that is not BLOCKED."""
    errors = ts.validate(gate_with(backlog, "GATE-F", status="DONE"), today=TODAY)
    assert "GATE-F: DONE needs a recorded GO verdict (result, date, by, source)" in errors
    errors = ts.validate(gate_with(backlog, "GATE-F", status="DONE", verdict=go(result="NO-GO")), today=TODAY)
    assert "GATE-F: DONE needs a GO verdict, not 'NO-GO'" in errors
    errors = ts.validate(gate_with(backlog, "GATE-F", verdict=go(result="NO-GO")), today=TODAY)
    assert any(e.startswith("GATE-F: a NO-GO verdict keeps the gate BLOCKED") for e in errors)
    # And a GO goes with DONE, so no other status reads "Verdict: GO" (Juno's S00-P25 review, F5).
    errors = ts.validate(gate_with(backlog, "GATE-F", status="BLOCKED", blocked_reason="r", verdict=go()), today=TODAY)
    assert "GATE-F: a GO verdict marks the gate DONE, not 'BLOCKED'" in errors
    blocked = gate_with(backlog, "GATE-F", status="BLOCKED", blocked_reason="Risk tests failed", verdict=go(result="NO-GO"))
    assert not [e for e in ts.validate(blocked, today=TODAY) if e.startswith("GATE-F")]
    assert not [e for e in ts.validate(gate_with(backlog, "GATE-F", status="DONE", verdict=go()), today=TODAY)
                if e.startswith("GATE-F")]
    bad = gate_with(backlog, "GATE-F", status="DONE",
                    verdict={"result": "YES", "date": TOMORROW.isoformat(), "by": "ghost", "source": "docs/NOPE.md",
                            "x": "1"})  # tomorrow, never a fixed day that one day stops being in the future
    errors = [e for e in ts.validate(bad, today=TODAY) if e.startswith("GATE-F")]
    assert any("verdict result must be GO or NO-GO" in e for e in errors)
    assert any(f"verdict date {TOMORROW.isoformat()} is in the future" in e for e in errors)
    assert any("verdict by 'ghost' is neither a team member id nor 'operator'" in e for e in errors)
    assert any("unknown field(s) x" in e for e in errors) and any("GATE-F verdict: source 'docs/NOPE.md'" in e for e in errors)


def test_gates_d_and_j_need_the_operators_own_go(backlog: dict[str, Any]) -> None:
    """CC-1 and Juno's S00-P25 review, F1 and F2: neither a team member's verdict nor a team member's note passes Gate D
    or Gate J, nor an operator's note dated on another day than the verdict; a "You" note dated on the verdict's day
    that answers a question does. Gate J's GO also needs S16, the test-dollar run, DONE (ADR-012 rule 5). What the
    words say is Juno's review: the errors say only what the code checks (round 2, R2-4; round 3, R3-4)."""
    team_note = {"date": "2026-10-20", "from": "Claude", "by": "quinn", "text": "Go."}
    for gid, plan in (("GATE-D", backlog), ("GATE-J", sprint_done(backlog, "S16"))):
        refused = REFUSED.format(gid)
        assert go_errors(plan, gid, [ASK, YOU], by="quinn") == [refused + "a verdict by 'operator', never a team member"]
        for notes, case in (([ASK], "no words"), ([ASK, team_note], "a team member's note")):
            assert go_errors(plan, gid, notes) == [refused + NO_NOTE], case
        assert go_errors(plan, gid, [ASK, dict(YOU, date="2026-10-12")]) == [
            refused + not_latest("2026-10-20", "2026-10-12")], "a note dated on another day"
        assert go_errors(plan, gid, [ASK, YOU]) == []
    # The real plan's S16 is not DONE: Gate J's GO waits for it.
    assert go_errors(backlog, "GATE-J", [ASK, YOU]) == [REFUSED.format("GATE-J") + "sprint S16 DONE (ADR-012 rule 5)"]
    assert not go_passes(backlog, "GATE-J", [ASK, YOU])


def test_the_operators_latest_word_must_be_the_one_on_the_verdicts_day(backlog: dict[str, Any]) -> None:
    """Juno's S00-P25 round 2, R2-1 a and b: the writer picks the verdict's date, so a GO dated on an old comment, or on
    words the operator took back, passed. The matching note must be the gate's latest "You" note, by day, and by the
    order the notes were added within a day. Any later word forces a re-read and a re-dated verdict."""
    refused = REFUSED.format("GATE-D")
    wait = {"date": "2026-10-21", "from": "You", "text": "no, wait"}
    # b. A later retraction: the GO dated 10-20 stays refused, and a re-dated GO needs a fresh question to answer.
    assert go_errors(backlog, "GATE-D", [ASK, YOU, wait]) == [refused + not_latest("2026-10-20", "2026-10-21")]
    again = {"date": "2026-10-21", "from": "Claude", "by": "nova", "needs_reply": True, "text": "Sure about GO?"}
    assert go_errors(backlog, "GATE-D", [ASK, YOU, wait, again, dict(wait, text="yes, go")], date="2026-10-21") == []
    assert go_errors(backlog, "GATE-D", [ASK, YOU, wait], date="2026-10-21") == [refused + NO_QUESTION]
    # A list the notes were not added in order to: the latest day wins, not the last listed.
    assert go_errors(backlog, "GATE-D", [ASK, wait, YOU]) == [refused + not_latest("2026-10-20", "2026-10-21")]
    # Of two notes from the verdict's day the one added last is the latest (the same day's retraction).
    assert go_errors(backlog, "GATE-D", [ASK, YOU, dict(YOU, text="no, wait")]) == [refused + NO_QUESTION]
    # A later note that is not the operator's is no later word from them.
    team_later = {"date": "2026-10-22", "from": "Claude", "by": "nova", "text": "Verdict recorded."}
    assert go_errors(backlog, "GATE-D", [ASK, YOU, team_later]) == []


def test_the_operators_word_must_answer_the_teams_question(backlog: dict[str, Any]) -> None:
    """Juno's S00-P25 round 2, R2-1: the matching note must come after a Claude note on the gate with needs_reply true,
    the rule that holds a card in "Your decisions", so it answers the team's question."""
    refused = REFUSED.format("GATE-D")
    quiet = dict(ASK, needs_reply=False)
    assert go_errors(backlog, "GATE-D", [YOU]) == [refused + NO_QUESTION]  # words with no question before them
    assert go_errors(backlog, "GATE-D", [quiet, YOU]) == [refused + NO_QUESTION]  # a note that asks for no reply
    assert go_errors(backlog, "GATE-D", [YOU, dict(ASK, date="2026-10-20")]) == [refused + NO_QUESTION]  # it came after
    # The question stands open until a note of theirs answers it: a first comment answers it, a later "go" does not.
    first = {"date": "2026-10-19", "from": "You", "text": "what is this gate for?"}
    note = {"date": "2026-10-19", "from": "Claude", "by": "nova", "needs_reply": False, "text": "It is the edge test."}
    assert go_errors(backlog, "GATE-D", [ASK, first, note, YOU]) == [refused + NO_QUESTION]
    assert go_errors(backlog, "GATE-D", [ASK, first, dict(note, needs_reply=True), YOU]) == []
    assert go_errors(backlog, "GATE-D", [ASK, note, YOU]) == []  # a note between does not answer it
    # S08-P11 review, F4: the question must be dated on or before the answer, not only listed before it.
    assert go_errors(backlog, "GATE-D", [dict(ASK, date="2026-10-21"), YOU]) == [refused + NO_QUESTION]
    assert go_errors(backlog, "GATE-D", [dict(ASK, date="2026-10-20"), YOU]) == []  # the same day is fine
    for day in ("soon", "10/19", "2026-10-19\n", "2026-10-32", None, 7):  # a question with no real day asks nothing
        assert not go_passes(backlog, "GATE-D", [dict(ASK, date=day), YOU]), day
    assert not go_passes(backlog, "GATE-D", [{k: v for k, v in ASK.items() if k != "date"}, YOU])
    # S08-P11 review, F6 (mutant N30): the position of the matching note counts among the objects only, so a note that
    # is not an object before it does not move the question into reach of an answer already given.
    assert go_errors(backlog, "GATE-D", [ASK, "x", first, YOU]) == [refused + NO_QUESTION, NO_WORDS]
    assert not go_passes(backlog, "GATE-D", [ASK, "x", first, YOU])
    assert go_errors(backlog, "GATE-D", [ASK, "x", YOU]) == [NO_WORDS]  # the gate rule itself is met; --check names "x"
    assert go_passes(backlog, "GATE-D", [ASK, "x", YOU])


def test_gate_j_is_not_given_before_s16_ended(backlog: dict[str, Any]) -> None:
    """Juno's S00-P25 round 2, R2-1 c: S16 DONE now is not "the words came after its results". The verdict must be dated
    on or after the day S16 ended, its recorded `finished` (ADR-012 rule 5). S08-P11 review, F2: with no `finished` day
    the planned `end` does not stand in for it, because a sprint that runs late would let a GO predate its results."""
    refused = REFUSED.format("GATE-J")
    notes = [ASK, YOU]
    assert go_errors(sprint_done(backlog, "S16", "2026-10-20"), "GATE-J", notes) == []  # on the day
    assert go_errors(sprint_done(backlog, "S16", "2026-10-19"), "GATE-J", notes) == []  # after it
    assert go_errors(sprint_done(backlog, "S16", "2026-10-21"), "GATE-J", notes) == [
        refused + "a verdict dated on or after the day sprint S16 ended, 2026-10-21 (ADR-012 rule 5: given after its "
        "results)"]
    # F2: no finished day, whatever the planned end says: refused in every reader, and --check names the sprint too.
    unrecorded = refused + "sprint S16 to record the day it ended (finished), because the GO is given after its results (ADR-012 rule 5)"
    for end in ("2026-10-01", "2026-10-19", "2027-06-27"):
        plan = sprint_done(backlog, "S16", None)
        next(s for s in plan["sprints"] if s["id"] == "S16")["end"] = end
        assert go_errors(plan, "GATE-J", notes) == [unrecorded], end
        assert not go_passes(plan, "GATE-J", notes), end
    # Fails closed: a finished day that is not a real day, in every reader, whatever the planned end would allow.
    for day in ("2026-10-1", "2026-10-19\n", "2026-02-30", 7, None, ""):
        plan = sprint_done(backlog, "S16", None)
        next(s for s in plan["sprints"] if s["id"] == "S16").update(finished=day, end="2026-10-01")
        assert not go_passes(plan, "GATE-J", notes), day
    assert go_passes(sprint_done(backlog, "S16"), "GATE-J", notes)
    # Only a DONE sprint counts: S16 planned to end before the GO, but not run, passes nothing (mutants N17, N18).
    for status in ("NOT STARTED", "IN PROGRESS", "REVIEW", "BLOCKED", "DEFERRED"):
        plan = sprint_done(backlog, "S16", "2026-10-19")
        next(s for s in plan["sprints"] if s["id"] == "S16").update(status=status, blocked_reason="r")
        assert not go_passes(plan, "GATE-J", notes), status
    # A set of DONE ids carries no day: a reader that passes one cannot pass Gate J (the day is part of its rule).
    gate = next(g for g in gate_with(sprint_done(backlog, "S16"), "GATE-J", status="DONE", verdict=go(by="operator"),
                                     notes=notes)["gates"] if g["id"] == "GATE-J")
    assert ts.gate_passed(gate, {"S16"}) is False
    # Gate D has no sprint to wait for.
    assert go_errors(backlog, "GATE-D", notes) == []


def test_finished_is_a_real_day_on_a_done_sprint(backlog: dict[str, Any]) -> None:
    """S08-P11: `finished`, the day a sprint ended, is what Gate J's verdict date is held against, so --check holds it to
    a real day, not in the future and not before the sprint started, on a DONE sprint only (review F3); and S16 needs
    it once DONE, because the planned end does not stand in for it (review F2)."""
    def errors_for(finished: Any, done: bool = True, start: str = "2026-10-01") -> list[str]:
        plan = sprint_done(backlog, "S16", None)
        sprint = next(s for s in plan["sprints"] if s["id"] == "S16")
        sprint.update(finished=finished, status="DONE" if done else "NOT STARTED", start=start)
        return [e for e in ts.validate(plan, today=TODAY) if e.startswith("S16")]

    assert errors_for("2026-10-19") == []
    assert errors_for("2026-10-01") == []  # the day it started
    assert errors_for("2026-09-30") == ["S16: finished 2026-09-30 is before start 2026-10-01"]  # F3
    assert errors_for("2026-10-19", start="2027-04-19") == ["S16: finished 2026-10-19 is before start 2027-04-19"]
    assert errors_for(TOMORROW.isoformat()) == [
        f"S16: finished {TOMORROW.isoformat()} is in the future (today is {TODAY.isoformat()}, UTC)"]
    for bad in ("2026-02-30", "2026-10-19\n", "19 Oct", 7, None, ""):
        assert errors_for(bad) == [f"S16: finished must be a real day, YYYY-MM-DD, got {bad!r}"], bad
    assert errors_for("2026-10-19", done=False) == [
        "S16: finished belongs to a DONE sprint only; remove it until the sprint is DONE"]
    # F2: S16 DONE with no finished day is refused; a sprint no gate waits on, and S16 not yet DONE, need none.
    needs = "S16: DONE needs finished, the UTC day it ended (YYYY-MM-DD): GATE-J's GO is dated against it (ADR-012 rule 5)"
    assert [e for e in ts.validate(sprint_done(backlog, "S16", None), today=TODAY) if e.startswith("S16")] == [needs]
    assert [e for e in ts.validate(backlog, today=TODAY) if e.startswith("S16")] == []  # NOT STARTED, as in the plan
    other = next(s["id"] for s in backlog["sprints"] if s["detail"] == "epic" and s["id"] != "S16")
    assert [e for e in ts.validate(sprint_done(backlog, other, None), today=TODAY) if e.startswith(other)] == []


@pytest.mark.parametrize("notes", [None, 7, {"date": "2026-10-20", "from": "You", "text": "go"}])
def test_gate_notes_that_are_not_a_list_are_reported_not_a_crash(backlog: dict[str, Any], notes: Any) -> None:
    """Juno's S00-P25 review, round 2, R2-5: a gate with "notes": null crashed --check with a TypeError in
    ``operator_go_problem``, before ``check_notes`` could report it. Notes that are not a list now read as none there:
    --check names them, and the gate's GO is not the operator's (the queue and dashboard tests cover their readers)."""
    plan = gate_with(sprint_done(backlog, "S16"), "GATE-J", status="DONE", verdict=go(by="operator"))
    gate = next(g for g in plan["gates"] if g["id"] == "GATE-J")
    gate["notes"] = notes  # set here: gate_with removes a field set to None
    assert [e for e in ts.validate(plan, today=TODAY) if e.startswith("GATE-J")] == [
        REFUSED.format("GATE-J") + NO_NOTE, "GATE-J: notes must be a list"]
    assert not ts.gate_passed(gate, ts.done_sprints(plan["sprints"]))


@pytest.mark.parametrize("text", ["", " ", "\n\t ", None, 7, ["go"]])
def test_a_note_with_no_words_refuses_the_go(backlog: dict[str, Any], text: Any) -> None:
    """Juno's S00-P25 round 3, R3-3: --check accepted a "You" note whose text was one space, and the gate passed in every
    reader. A note needs text with something in it (``check_notes``), and a blank "You" note is never the matching note.
    S08-P11 review, F5: nor is it skipped as a later word: a plan --check never saw would pass a GO that a later blank
    note, perhaps a retraction, put in doubt. Any "You" note without words refuses the GO."""
    blank = dict(YOU, text=text)
    refused = REFUSED.format("GATE-D")
    assert go_errors(backlog, "GATE-D", [ASK, blank]) == [refused + BAD_YOU, NO_WORDS]
    later = dict(blank, date="2026-10-21")  # F5: after real words, and it still refuses
    assert go_errors(backlog, "GATE-D", [ASK, YOU, later]) == [refused + BAD_YOU, NO_WORDS]
    assert not go_passes(backlog, "GATE-D", [ASK, YOU, later]) and not go_passes(backlog, "GATE-D", [ASK, blank])
    assert not go_passes(backlog, "GATE-D", [dict(blank, date="2026-10-18"), ASK, YOU])  # and before them
    # And a note with words passes check_notes: no other note changed.
    assert go_errors(backlog, "GATE-D", [ASK, YOU]) == [] and go_passes(backlog, "GATE-D", [ASK, YOU])


def test_a_question_in_notes_that_cannot_be_read_is_held(backlog: dict[str, Any]) -> None:
    """Juno's S00-P25 round 3, R3-1 and R3-3: ``open_question`` read a ``notes`` that is not a list as "no question", so
    the queue offered the entry to the next cycle and "Waiting on you" left it out; and it crashed on a notes list that
    holds something that is not an object. Now it holds the entry, and skips what cannot carry ``needs_reply``."""
    question = ts.open_question({"id": "S50-P01", "notes": 7})
    assert question is not None and question["needs_reply"] is True and question["from"] == "Claude"
    assert question["date"] == "?" and "not a list" in question["text"]
    assert ts.open_question({"id": "S50-P01", "notes": None}) is not None
    assert ts.open_question({"id": "S50-P01", "notes": {"from": "Claude", "needs_reply": True}}) is not None
    assert ts.open_question({"id": "S50-P01"}) is None  # no notes at all: nothing waits
    assert ts.open_question({"id": "S50-P01", "notes": []}) is None
    # Elements that are not objects are skipped, and the readable ones still decide.
    assert ts.open_question({"notes": ["x", None, 3, [ASK], ASK, "y"]}) == ASK
    assert ts.open_question({"notes": [ASK, "x", YOU, None]}) is None
    assert ts.open_question({"notes": ["x", None, 3]}) is None
    # Each caller gets its own stand-in: changing one does not change the next.
    ts.open_question({"notes": 7})["text"] = "changed"
    assert ts.open_question({"notes": 7})["text"] != "changed"
    # --check still reports the notes (the plan is refused, so nothing reaches the board).
    plan = copy.deepcopy(backlog)
    plan["sprints"][0]["notes"] = [ASK, "x"]
    assert "each note needs from and text" in " ".join(ts.validate(plan, today=TODAY))
    # The "Waiting on you" report holds such an entry too.
    plan["sprints"][0]["notes"] = 7
    assert plan["sprints"][0]["id"] in [i.id for i in ts.pm_report(plan).waiting]


def test_a_gate_rule_is_worded_as_the_code_checks_it() -> None:
    """Juno's S00-P25 round 3, R3-4: the code checks the "You" label, not who wrote the note, so the text says "a note
    marked as the operator's" and says the code cannot tell who wrote the words (docs/TEAM.md; the error texts)."""
    team = (ROOT / "docs" / "TEAM.md").read_text(encoding="utf-8")
    assert "note marked as the operator's" in team and "cannot tell what the words say or who wrote them" in team
    assert "a note from the operator" not in team
    # S08-P11 review, F7: what the text claims is what the code does.
    assert "else its planned `end`" not in team and "`finished` day" in team and "no fallback" in team
    assert "dated on or before it" in team and "every note marked as the operator's" in team
    assert "(\"2026-02-30\" passes in notes," not in team


def test_a_verdict_source_fails_closed_without_git(tmp_path: Path) -> None:
    """Juno's S00-P25 review, F3: outside a git work tree no verdict source can be checked, so --check fails, as it
    does for breakthroughs; an untracked file never passes."""
    if not shutil.which("git"):
        pytest.skip("git not available")
    (tmp_path / "untracked.md").write_text("x\n", encoding="utf-8")
    plan = {"gates": [{"id": "GATE-F", "status": "DONE", "verdict": dict(go(), source="untracked.md")}]}
    errors: list[str] = []
    ts.check_gate_verdicts(plan, {"juno"}, errors, TODAY, tmp_path)
    assert len(errors) == 1 and errors[0].startswith("gates: git could not list the tracked files"), errors


def test_a_gate_card_says_why_it_is_blocked_its_verdict_and_who_decides(backlog: dict[str, Any]) -> None:
    """CC-2: the gate card shows 'Blocked because', like sprint and package cards; and the verdict and its decider."""
    changed = gate_with(backlog, "GATE-F", status="BLOCKED", blocked_reason="Risk tests failed", verdict=go(result="NO-GO"))
    card = next(c for c in ts.desired_board(changed, []).cards if c.key == "GATE-F")
    assert "- **Blocked because:** Risk tests failed" in card.desc
    assert "- **Verdict:** NO-GO on 2026-10-20 by juno (source: `AGENTS.md`)" in card.desc
    assert "- **Who decides:** the team: Atlas records the verdict after Juno's review" in card.desc
    gate_d = next(c for c in ts.desired_board(backlog, []).cards if c.key == "GATE-D")
    assert "- **Who decides:** the operator (a GO needs the operator's own recorded words)" in gate_d.desc
    assert "Blocked because" not in gate_d.desc and "**Verdict:**" not in gate_d.desc
    # An old blocked_reason does not show once the gate is passed (Juno's S00-P25 review, M11), and a gate DONE with no
    # GO stays among the gates, unpassed, on every reader (F4): the board here, the queue and dashboard in their tests.
    passed = gate_with(backlog, "GATE-F", status="DONE", blocked_reason="Risk tests failed", verdict=go())
    card = next(c for c in ts.desired_board(passed, []).cards if c.key == "GATE-F")
    assert "Blocked because" not in card.desc and card.list_name == ts.DONE and card.due_complete
    unchecked = next(c for c in ts.desired_board(gate_with(backlog, "GATE-F", status="DONE"), []).cards
                     if c.key == "GATE-F")
    assert unchecked.list_name == ts.GATES and not unchecked.due_complete


def test_the_board_card_of_gate_j_follows_s16(backlog: dict[str, Any]) -> None:
    """Juno's S00-P25 round 3, R3-2 (mutant N19): the gate's card moves to Done and is due-complete only when
    ``gate_passed`` says so, on S16's state and last day as well as on the words."""
    def card(plan: dict[str, Any]) -> ts.Card:
        changed = gate_with(plan, "GATE-J", status="DONE", verdict=go(by="operator"), notes=[ASK, YOU])
        return next(c for c in ts.desired_board(changed, []).cards if c.key == "GATE-J")

    unrun = copy.deepcopy(backlog)
    next(s for s in unrun["sprints"] if s["id"] == "S16")["end"] = "2026-10-01"  # planned before the GO, never run
    assert (card(unrun).list_name, card(unrun).due_complete) == (ts.GATES, False)
    ended = sprint_done(backlog, "S16", "2026-10-19")
    assert (card(ended).list_name, card(ended).due_complete) == (ts.DONE, True)
    late = sprint_done(backlog, "S16", "2026-10-21")  # ended after the GO
    assert (card(late).list_name, card(late).due_complete) == (ts.GATES, False)


def test_an_operator_note_with_no_real_day_refuses_the_go(backlog: dict[str, Any]) -> None:
    """S08-P11 review, F1: a retraction recorded with a date that is not a real day ("2026-10-32", "2026-10-21\n")
    passed --check, and the gate rule skipped it, so a GO the operator took back still passed. --check now holds every
    note's date to a real day, and any "You" note without one refuses the GO, before or after the matching note."""
    refused = REFUSED.format("GATE-D")
    for day in (None, "soon", "2026-10-21\n", "2026-10-32", "2026-02-30", 20261021):
        wait = {"date": day, "from": "You", "text": "no, wait"}
        assert go_errors(backlog, "GATE-D", [ASK, YOU, wait]) == [refused + BAD_YOU, BAD_DAY], day  # the retraction
        assert go_errors(backlog, "GATE-D", [ASK, dict(YOU, date=day)]) == [refused + BAD_YOU, BAD_DAY], day
        assert not go_passes(backlog, "GATE-D", [ASK, YOU, wait]), day  # the queue, board and dashboard rule
        assert not go_passes(backlog, "GATE-D", [wait, ASK, YOU]), day
    # --check's other dates are held to the form too: a trailing line break no longer passes.
    plan = copy.deepcopy(backlog)
    plan["updated"] = "2026-10-29\n"
    assert "updated must be YYYY-MM-DD" in ts.validate(plan, today=TODAY)


def test_real_day_accepts_only_a_real_iso_day() -> None:
    """S08-P11: the gate rules compare days as text, so only a real YYYY-MM-DD string is a day."""
    from planning_rules import real_day  # scripts/ is on the path: trello_sync puts it there
    assert real_day("2026-10-20") == "2026-10-20" and real_day("2024-02-29") == "2024-02-29"
    for bad in ("2026-10-20\n", " 2026-10-20", "2026-10-2", "2026-13-01", "2026-02-30", "2025-02-29",
                "\u0662\u0660\u0662\u0666-\u0661\u0660-\u0662\u0660", "20261020", "", None, 20261020, ["2026-10-20"]):
        assert real_day(bad) == "", bad


def test_a_note_from_anyone_but_claude_or_you_refuses_the_go(backlog: dict[str, Any]) -> None:
    """S08-P11 review round 2, R2-N1: a retraction written with sender "you", "You " or "Operator" is skipped by the
    exact-match rule, so the GO would still pass. Every note must come from exactly "Claude" or "You"."""
    for sender in ("you", "You ", "Operator"):
        wait = {"date": "2026-10-21", "from": sender, "text": "no, wait"}
        assert not go_passes(backlog, "GATE-D", [ASK, YOU, wait]), sender
        assert NO_WORDS in go_errors(backlog, "GATE-D", [ASK, YOU, wait]), sender  # --check refuses the note itself
    # R3-1: a wrong-sender retraction listed first but dated later; and the sender rule on a package note.
    pkg = backlog["sprints"][0]["packages"][0]
    pkg.setdefault("notes", []).append({"date": "2026-10-21", "from": "you", "text": "hi"})
    assert any("each note needs from and text" in e for e in ts.validate(backlog, today=TODAY))
    wait = {"date": "2026-10-22", "from": "you", "text": "no, wait"}
    assert not go_passes(backlog, "GATE-D", [wait, ASK, YOU])
