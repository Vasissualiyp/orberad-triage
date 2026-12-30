import threading

import pytest
from agentctl_core.kernel.errors import PointError

from actl_triage import sections


def item(name="jobs", build=lambda ctx: {}, **more):
    return {"id": name, "title": name.title(), "build": build, **more}


def test_valid_and_refused_items():
    sections.validate(item(order=5), "x")
    for bad in (None, {}, item(""), item(build="no"), item(order="1"), item("x" * 61)):
        with pytest.raises(PointError):
            sections.validate(bad, "x")


def test_answers_are_ordered_and_capped():
    def build(ctx):
        return {"per_project": {"app": ["y" * 400] * 60}, "flags": {"app": ["odd"]}}

    found = sections.run([item("b", build), item("a", order=200)], {})
    assert [f["id"] for f in found] == ["b", "a"]
    lines = found[0]["per_project"]["app"]
    assert len(lines) == 50 and len(lines[0]) == 300
    assert found[1] == {
        "id": "a",
        "title": "A",
        "error": None,
        "per_project": {},
        "lines": [],
        "flags": {},
    }


def test_a_provider_that_raises_or_hangs_is_one_line():
    release = threading.Event()

    def broken(ctx):
        raise ValueError("no data")

    found = sections.run([item("a", broken)], {})[0]
    assert found["lines"] == ["A: unavailable (no data)"]
    found = sections.run([item("b", lambda ctx: release.wait(30))], {}, budget_s=0.2)[0]
    release.set()
    assert found["lines"] == ["B: unavailable (no answer within 0.2 s)"]
    assert sections.run([item("c", lambda ctx: None)], {})[0]["error"] == "gave no table"
