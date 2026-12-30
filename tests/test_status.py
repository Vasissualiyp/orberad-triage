from types import SimpleNamespace

import pytest
from agentctl_core.model.ids import sid
from agentctl_core.model.types import HostRow

from actl_triage import status
from conftest import agent

NOW = 1_735_700_400.0  # 2025-01-01T03:00:00Z
CONF = [
    {"name": "Big Shop", "path": "/w/shop"},
    {"name": "shop-web", "path": "/w/shop/web"},
    {"name": "far", "host": "box2", "path": "~/x"},
    {"name": "home", "path": "~/notes"},
]


def build(records, targets=(), result=None, hosts=()):
    result = result or {"flags": {}, "partners": {}}
    return status.build(records, hosts, result, CONF, "box1", targets, NOW, "/h/u")


def names(data):
    return [g["name"] for g in data["projects"]]


def test_grouping():
    data = build(
        [
            agent("fake-1", cwd="/w/shop/web/src"),
            agent("fake-2", cwd="/w/shop/api"),
            agent("fake-3", cwd="/h/u/notes/a"),
            agent("fake-4", cwd="/w/other/thing", project="kite"),
            agent("fake-5", cwd="/w/loose/place"),
            agent("fake-6", host="box2", cwd="~/x"),
            agent("fake-7", cwd=""),
        ]
    )
    assert names(data) == ["shop-web", "Big Shop", "home", "kite", "place", "x", "?"]


def test_order_flags_and_left_out():
    since = "2025-01-01T02:50:00+00:00"
    records = [
        agent("fake-1", cwd="/w/shop", state_since="2025-01-01T01:00:00+00:00"),
        agent("fake-2", cwd="/w/shop", state_since=since),
        agent("fake-3", cwd="/w/shop", state="needs_permission"),
        agent("fake-4", cwd="/w/shop", state="limited"),
        agent("fake-5", cwd="/w/shop", state="dead"),
        agent("fake-6", cwd="/w/shop", parent="fake-1"),
        agent("fake-7", cwd="/w/shop", state="done", state_since=since, dismissed_since=since),
    ]
    result = {
        "flags": {"box1/fake-2": [{"rule": "r", "text": "look"}]},
        "partners": {"box1/fake-1": ["box1/fake-2"]},
    }
    (group,) = build(records, result=result)["projects"]
    assert [a["ref"][-1] for a in group["agents"]] == ["3", "2", "1", "4"]
    assert group["flags"] == ["needs you", "limited", "conflict", "flagged"]
    assert group["conflicts"] == [sid("box1", "fake-2")]


def test_the_quoted_line_is_shorter_when_quiet():
    long = "word " * 100
    records = [agent("fake-1", last_output=long), agent("fake-2", state="done", last_output=long)]
    rows = build(records)["projects"][0]["agents"]
    assert sorted(len(a["last_output"]) for a in rows) == [160, 300]


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("big_shop", ["Big Shop"]),
        ("the shopweb agents", ["shop-web"]),
        ("Big Shpo", ["Big Shop"]),
        ("shop-web and home", ["shop-web", "home"]),
        ("flaky", ["home"]),
        ("nothing-like-it", []),
    ],
)
def test_targets(target, expected):
    records = [
        agent("fake-1", cwd="/w/shop/web"),
        agent("fake-2", cwd="/w/shop"),
        agent("fake-3", cwd="/h/u/notes", task="mend the flaky thing"),
    ]
    data = build(records, [target])
    assert names(data) == expected
    assert data["unmatched"] == ([] if expected else [target])


def test_target_by_short_id():
    records = [agent("fake-1", cwd="/w/shop/web"), agent("fake-2", cwd="/h/u/notes")]
    assert names(build(records, [sid("box1", "fake-2")[:4]])) == ["home"]


def test_machines_down():
    rows = [
        HostRow("box1", local=True),
        HostRow("box2", up=False, error="nope", age_s=300.0, x={"status": "timeout"}),
        HostRow("box3", stale=True),
    ]
    assert build([], hosts=rows)["hosts_down"] == [
        {"host": "box2", "status": "timeout", "error": "nope", "age_s": 300.0}
    ]


def test_sections_are_merged(rt, monkeypatch):
    def fill(ctx):
        assert ctx["projects"][0]["refs"] == ["box1/fake-1"]
        assert ctx["projects"][0]["cwds"] == ["/w/shop"]
        assert ctx["targets"] == []
        return {
            "per_project": {"shop": ["jobs: 2 running"], "gone": ["x"]},
            "flags": {"shop": ["queue stalled"]},
            "lines": ["loose: 1"],
        }

    class Points:
        def defined(self):
            return ("triage.sections",)

        def items(self, name):
            return ({"id": "jobs", "title": "Jobs", "build": fill},)

    records = [agent("fake-1", cwd="/w/shop")]
    monkeypatch.setattr(status.fleet, "records", lambda **kw: records)
    monkeypatch.setattr(status.fleet, "snapshot", lambda: SimpleNamespace(hosts=()))
    rt.points = Points()
    data = status.gather(now=NOW)
    (group,) = data["projects"]
    assert group["extra"] == ["jobs: 2 running"] and group["flags"] == ["queue stalled"]
    assert data["lines"] == ["loose: 1"] and data["limits"] == []
    assert "_cwds" not in group
