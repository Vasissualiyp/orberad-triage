import builtins
import json

from agentctl_core.model import ids

from actl_triage import cardfield
from conftest import agent

FLAG = {"rule": "r", "text": "look", "since": None, "notify": False, "escalate": False}


def store(rt, flags, partners):
    rt.store("flags").write({"at": 1, "flags": flags, "partners": partners, "clashes": []})


def test_value_from_the_stored_result(rt):
    assert cardfield.value(agent("fake-1")) is None
    store(
        rt, {"box1/fake-1": [FLAG] * 7}, {"box1/fake-1": [f"box1/fake-{n}" for n in range(2, 10)]}
    )
    found = cardfield.value(agent("fake-1"))
    assert found["flags"] == [{"text": "look"}] * 5
    assert found["conflicts"] == [ids.sid("box1", f"fake-{n}") for n in range(2, 7)]
    assert cardfield.value(agent("fake-99")) is None
    assert "/" not in json.dumps(found)


def test_the_file_is_read_only_when_it_changes(rt, monkeypatch):
    store(rt, {"box1/fake-1": [FLAG]}, {})
    assert cardfield.value(agent("fake-1"))
    opened = []
    real = builtins.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    cardfield.value(agent("fake-1"))
    assert not [o for o in opened if o.endswith("flags.json")]
    store(rt, {}, {})
    assert cardfield.value(agent("fake-1")) is None


def test_a_broken_file_shows_nothing(rt):
    path = rt.store("flags").path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    assert cardfield.value(agent("fake-1")) is None
