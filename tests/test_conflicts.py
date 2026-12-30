from conftest import agent
from orberad_triage import conflicts, recview


def row(key, top, branch="dawn", common="/srv/docs/.git", **fields):
    view = recview.view(agent(key, **fields))
    return view, {"top": top, "common": common, "branch": branch}


def made(*pairs):
    views = [v for v, _ in pairs]
    return conflicts.rows(views, {v["ref"]: fact for v, fact in pairs})


def test_one_checkout():
    rows = made(
        row("fake-1", "/srv/docs"),
        row("fake-2", "/srv/docs"),
        row("fake-3", "/srv/tide", common="/srv/tide/.git"),
    )
    assert conflicts.find(rows) == [
        {
            "kind": "checkout",
            "host": "box1",
            "top": "/srv/docs",
            "branch": "",
            "repo": "docs",
            "checkouts": 1,
            "refs": ["box1/fake-1", "box1/fake-2"],
        }
    ]


def test_one_branch_in_two_checkouts():
    rows = made(
        row("fake-2", "/srv/docs-blue"),
        row("fake-1", "/srv/docs"),
        row("fake-3", "/srv/docs-red", branch="dusk"),
    )
    (clash,) = conflicts.find(rows)
    assert (clash["kind"], clash["branch"], clash["checkouts"]) == ("branch", "dawn", 2)
    assert conflicts.conflicts(rows) == {
        "box1/fake-1": ["box1/fake-2"],
        "box1/fake-2": ["box1/fake-1"],
    }


def test_other_machines_never_clash():
    assert (
        conflicts.find(made(row("fake-1", "/srv/docs"), row("fake-1", "/srv/docs", host="box2")))
        == []
    )


def test_idle_dead_and_subagents_are_left_out():
    rows = made(
        row("fake-1", "/srv/docs"),
        row("fake-2", "/srv/docs", state="idle"),
        row("fake-3", "/srv/docs", state="dead"),
        row("fake-4", "/srv/docs", parent="fake-1"),
    )
    assert conflicts.conflicts(rows) == {} and conflicts.find(rows) == []


def test_an_agent_that_was_looked_at_or_dismissed_is_left_out():
    since = "2025-01-01T00:00:00+00:00"
    rows = made(
        row("fake-1", "/srv/docs"),
        row("fake-2", "/srv/docs", state="done", seen_at="2025-01-01T00:05:00+00:00"),
        row("fake-3", "/srv/docs", state="done", dismissed_since=since),
    )
    assert conflicts.conflicts(rows) == {} and conflicts.find(rows) == []


def test_partners_are_sorted():
    rows = made(row("fake-3", "/srv/docs"), row("fake-1", "/srv/docs"), row("fake-2", "/srv/docs"))
    assert conflicts.conflicts(rows)["box1/fake-3"] == ["box1/fake-1", "box1/fake-2"]
