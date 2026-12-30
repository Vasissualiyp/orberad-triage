from orberad_triage import limitlines

NOW = 1_000_000.0


def window(label, percent, resets_at):
    return {"label": label, "used_percent": percent, "resets_at": resets_at}


def test_lines():
    snapshot = {
        "tools": [
            {
                "label": "Tool A",
                "stale": False,
                "windows": [window("5h", 12.6, NOW + 7200), window("wk", 80.0, NOW - 1)],
            },
            {"label": "Tool B", "stale": True, "windows": [window("mo", 0, None)]},
            {"label": "Tool C", "windows": []},
        ]
    }
    assert limitlines.lines(snapshot, NOW) == [
        "Tool A: 5h 12% (resets in 2h) · wk 80%",
        "Tool B: mo 0% (stale)",
    ]


def test_malformed_gives_nothing():
    for bad in (None, {}, {"tools": 3}, {"tools": [{}]}, {"tools": [{"windows": [{}]}]}, []):
        assert limitlines.lines(bad, NOW) == []


def test_no_service(rt):
    assert limitlines.snapshot() is None


def test_a_service_that_raises(rt):
    class Services:
        def get(self, name, spec):
            class Broken:
                def snapshot(self):
                    raise OSError("no")

            return Broken()

    rt.services = Services()
    assert limitlines.snapshot() is None
