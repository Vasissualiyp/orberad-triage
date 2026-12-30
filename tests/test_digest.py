import pytest

from conftest import agent
from orberad_triage import digest

NOW = 1_735_700_400.0  # 2025-01-01T03:00:00Z
OLD = "2024-12-30T00:00:00+00:00"


@pytest.mark.parametrize(("text", "seconds"), [("90m", 5400), ("2h", 7200), ("1d", 86400)])
def test_since(text, seconds):
    assert digest.parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["5x", "", "12", "h"])
def test_bad_since(text):
    with pytest.raises(ValueError, match="duration must look like 90m, 12h or 3d"):
        digest.parse_duration(text)


def test_window_order_and_counts():
    records = [
        agent("fake-1", state="done", state_since=OLD, project="b"),
        agent("fake-2", state="working", state_since=OLD, project="b"),
        agent(
            "fake-3",
            state="done",
            state_since=OLD,
            project="a",
            last_user_at="2025-01-01T02:00:00+00:00",
        ),
        agent("fake-4", state="error", project="a", state_since="2025-01-01T02:59:00+00:00"),
        agent("fake-5", state="dead", state_since=OLD),
        agent("fake-6", parent="fake-2"),
    ]
    data = digest.build_v2(records, [], 7200 * 2, NOW)
    assert [(r["project"], r["ref"][-1]) for r in data["rows"]] == [
        ("a", "4"),
        ("a", "3"),
        ("b", "2"),
    ]
    assert data["counts"] == {"need_you": 1, "working": 1, "background": 0}


def test_row_texts_are_cut():
    rec = agent(
        "fake-1", state="done", task="t" * 200, last_output="o " * 300, background="1 monitor"
    )
    (row,) = digest.build([rec], 10**9, NOW)
    assert row["state"] == "background"
    assert (len(row["asked"]), len(row["last_output"])) == (160, 160)
