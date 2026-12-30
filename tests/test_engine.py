import threading
from pathlib import Path

import pytest

from conftest import agent, repo
from orberad_triage import engine, rules, runtime
from orberad_triage.service import FlagsService

RULES = [
    {"name": "quiet", "when": {"state": "done"}, "flag": "done and unread"},
    {"name": "tell", "when": {"state": "done"}, "flag": "look at it", "notify": True},
    {"name": "raise", "when": {"state": "error"}, "flag": "broken", "escalate": True},
]


@pytest.fixture
def fleet(monkeypatch):
    records = []
    monkeypatch.setattr(engine.fleet, "records", lambda **kwargs: list(records))
    monkeypatch.setattr(engine, "LISTEN_S", 0)
    monkeypatch.setattr(engine, "_passes", [0])
    monkeypatch.setattr(engine, "_raised", set())
    return records


@pytest.fixture
def made(own_home):
    return runtime.for_tests(Path(own_home["ORBERAD_HOME"]), {"rule": RULES})


def journal(rt, name):
    found = []
    for day in rt.journal().days():
        found += [event for _, event in rt.journal().read(day) if event.name == name]
    return found


def test_flags_partners_and_errors(made, fleet, tmp_path):
    path = str(repo(tmp_path, "r"))
    fleet += [agent("fake-1", state="done", cwd=path), agent("fake-2", cwd=path)]
    result = engine.compute()
    assert [f["rule"] for f in result["flags"]["box1/fake-1"]] == ["quiet", "tell"]
    assert result["partners"]["box1/fake-2"] == ["box1/fake-1"]
    assert result["errors"] == []
    assert FlagsService().flags() == result["flags"]
    assert FlagsService().conflicts() == result["partners"]


def test_invalid_rules_still_give_conflicts(made, fleet, tmp_path):
    path = rules.rules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("nonsense")
    where = str(repo(tmp_path, "r"))
    fleet += [agent("fake-1", state="done", cwd=where), agent("fake-2", cwd=where)]
    result = engine.compute()
    assert result["flags"] == {} and result["errors"]
    assert result["partners"]


def test_current_reuses_until_stale_or_the_rules_change(made, fleet):
    fleet.append(agent("fake-1", state="done"))
    first = engine.current()
    fleet.clear()
    made.clock.advance(29)
    assert engine.current() == first
    made.clock.advance(2)
    assert engine.current()["flags"] == {}
    fleet.append(agent("fake-1", state="done"))
    path = rules.rules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[[rule]]\nname = "more"\nflag = "another"\n')
    assert [f["rule"] for f in engine.current()["flags"]["box1/fake-1"]][-1] == "more"


def test_one_note_per_episode(made, fleet):
    fleet += [agent("fake-1", state="done", name="otter"), agent("fake-2", state="error")]
    stop = threading.Event()
    engine.run_pass(stop)
    engine.run_pass(stop)
    assert len(journal(made, "triage.flagged")) == 3
    titles = sorted(e.data["title"] for e in journal(made, "notify.request"))
    assert titles[-1] == "otter: look at it"
    assert titles[0].endswith(" needs you: broken") and len(titles) == 2
    made.clock.advance(8 * 24 * 3600)  # a flag that stays is never raised again
    engine.run_pass(stop)
    assert len(journal(made, "notify.request")) == 2
    fleet[0] = agent("fake-1", state="done", state_since="2025-02-02T00:00:00+00:00")
    engine.run_pass(stop)
    assert len(journal(made, "notify.request")) == 3


def new_process(monkeypatch):
    monkeypatch.setattr(engine, "_passes", [0])
    monkeypatch.setattr(engine, "_raised", set())


def test_the_first_pass_waits_until_the_server_listens(made, fleet, monkeypatch):
    fleet.append(agent("fake-2", state="error"))
    said = []

    class Stop(threading.Event):
        def wait(self, timeout=None):
            said.append((timeout, len(journal(made, "notify.request"))))
            return False

    monkeypatch.setattr(engine, "LISTEN_S", 3.0)
    for _ in range(2):
        engine.run_pass(Stop())
    assert said == [(3.0, 0)]
    assert len(journal(made, "notify.request")) == 1


def test_a_note_carries_the_registered_kind(made, fleet):
    fleet.append(agent("fake-2", state="error"))
    engine.run_pass(threading.Event())
    (note,) = journal(made, "notify.request")
    assert note.data["kind"] == engine.NOTE_KIND and note.data["ref"] == "box1/fake-2"


def test_a_crash_before_the_mark_repeats_a_note_and_loses_none(made, fleet, monkeypatch):
    fleet.append(agent("fake-2", state="error"))
    result, by_ref = engine._compute(None)

    def crash(self, data):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(type(made.store("episodes")), "_save", crash)
        with pytest.raises(KeyboardInterrupt):
            engine.episodes(result, by_ref)
    assert len(journal(made, "notify.request")) == 1
    new_process(monkeypatch)
    assert engine.episodes(result, by_ref) == 1
    new_process(monkeypatch)
    assert engine.episodes(result, by_ref) == 0


def test_a_journal_that_fails_is_tried_again(made, fleet, monkeypatch):
    fleet += [agent("fake-2", state="error"), agent("fake-3", state="error")]
    result, by_ref = engine._compute(None)

    def full(self, event):
        raise OSError("no space")

    with monkeypatch.context() as patch:
        patch.setattr(type(made.journal()), "append", full)
        assert engine.episodes(result, by_ref) == 0
    assert engine.episodes(result, by_ref) == 2
    assert engine.episodes(result, by_ref) == 0


def test_a_store_that_fails_does_not_repeat_a_note_every_pass(made, fleet, monkeypatch):
    fleet.append(agent("fake-2", state="error"))

    def full(self, data):
        raise OSError("no space")

    monkeypatch.setattr(type(made.store("episodes")), "_save", full)
    for _ in range(3):
        engine.run_pass(threading.Event())
    assert len(journal(made, "notify.request")) == 1


def test_a_long_flag_that_is_unknown_for_a_moment_is_no_new_one(made, fleet):
    fleet.append(agent("fake-2", state="error"))
    for _ in range(9):
        engine.run_pass(threading.Event())
        made.clock.advance(24 * 3600 + 1)
    (kept,) = fleet
    fleet.clear()
    engine.run_pass(threading.Event())
    fleet.append(kept)
    engine.run_pass(threading.Event())
    assert len(journal(made, "notify.request")) == 1


def test_a_stored_result_of_another_shape_is_not_used(made, fleet):
    made.store("flags").write({"at": made.clock.now(), "rules": rules.signature()})
    assert engine.current()["flags"] == {}


def test_cards_are_announced_when_badges_change(made, fleet):
    stop = threading.Event()
    fleet.append(agent("fake-1", state="done"))
    for _ in range(3):
        engine.run_pass(stop)
    # the first two passes name every badged agent, the third has nothing new
    assert [e.data["refs"] for e in journal(made, "triage.cards")] == [["box1/fake-1"]] * 2
    fleet.clear()
    engine.run_pass(stop)
    assert journal(made, "triage.cards")[-1].data["refs"] == ["box1/fake-1"]
    assert len(journal(made, "triage.cards")) == 3


def test_too_many_changed_cards_means_all(made):
    engine._announce([f"box1/fake-{n:012d}" for n in range(400)])
    engine._announce([f"box1/fake-{n}" for n in range(501)])
    assert [e.data for e in journal(made, "triage.cards")] == [{}, {}]


def test_a_pass_never_raises(made, monkeypatch):
    def broken(**kwargs):
        raise OSError("no")

    monkeypatch.setattr(engine.fleet, "records", broken)
    engine.run_pass(threading.Event())
    assert FlagsService().flags() == {}
