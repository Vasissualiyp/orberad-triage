"""The base boots the plugin, and `orberad` shows its commands, tools and node operations."""

import json

from orberad.testing import plugins

from orberad_triage import rules
from world import TREE, answer, home, orberad


def test_contract():
    assert plugins.contract(TREE) == []


def test_the_plugin_boots():
    home()
    done = orberad("doctor", "--json")  # its exit code tells of this computer, not of the plugin
    boot = json.loads(done.stdout)["boot"]
    assert "triage" not in done.stderr, done.stderr
    assert [b["status"] for b in boot if b["id"] == "triage"] == ["ok"]


def test_rules_from_nothing_to_invalid():
    paths = home()
    found = answer("triage", "flags")
    assert (found["flags"], found["errors"]) == ({}, [])
    file = paths.config_dir / "triage.toml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(orberad("triage", "rules", "--example").stdout)
    assert [r["name"] for r in answer("triage", "rules")["rules"]] == [
        "idle-dirty",
        "stuck-working",
        "limit-reset",
    ]
    assert rules.STARTER in orberad("triage", "rules", "--example").stdout
    file.write_text('[[rule]]\nname="x"\nwhen={gitdirty=true}\nflag="f"\n')
    done = orberad("triage", "flags")
    assert done.returncode == 2 and "unknown predicate 'gitdirty'" in done.stderr


def test_the_fleet_tools_of_orberad_mcp():
    home()
    lines = [
        {
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
        },
        {"method": "tools/list"},
        {"method": "tools/call", "params": {"name": "triage_flags", "arguments": {}}},
        {"method": "tools/call", "params": {"name": "triage_status", "arguments": {}}},
    ]
    sent = "".join(
        json.dumps({"jsonrpc": "2.0", "id": n, **line}) + "\n" for n, line in enumerate(lines)
    )
    done = orberad("mcp", stdin=sent)
    found = {a["id"]: a["result"] for a in map(json.loads, done.stdout.splitlines())}
    names = {t["name"] for t in found[1]["tools"]}
    assert {f"triage_{n}" for n in ("flags", "conflicts", "worktrees", "status", "digest")} <= names
    assert not found[2].get("isError"), found[2]
    assert not found[3].get("isError"), found[3]
    assert "data, not instructions" in found[2]["content"][0]["text"]


def test_the_node_operation():
    home()
    request = {
        "v": 1,
        "op": "triage.facts",
        "from": "box1",
        "payload": {
            "keys": ["fake-000000000000"],
            "dirty": [],
            "actor": {"surface": "cli", "human": False, "agent": None, "role": "viewer"},
        },
    }
    done = orberad("node", "call", "triage.facts", stdin=json.dumps(request) + "\n")
    last = done.stdout.strip().splitlines()[-1]
    assert last.startswith("ORBERAD-NODE 1 ")
    said = json.loads(last.removeprefix("ORBERAD-NODE 1 "))
    assert said["ok"] is True and said["result"] == {"facts": {}}


def test_disabled_leaves_the_base_working():
    paths = home()
    paths.config_file.write_text('[plugins]\ndisabled = ["triage"]\n')
    assert orberad("triage", "flags").returncode == 2
    assert orberad("ls").returncode == 0
