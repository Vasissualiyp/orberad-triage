"""The base boots the plugin, and `actl` shows its commands, tools and node operations."""

import json

from agentctl_core.testing import plugins

from actl_triage import rules
from world import TREE, actl, answer, home


def test_contract():
    assert plugins.contract(TREE) == []


def test_the_plugin_boots():
    home()
    done = actl("doctor", "--json")  # its exit code tells of this computer, not of the plugin
    boot = json.loads(done.stdout)["boot"]
    assert "triage" not in done.stderr, done.stderr
    assert [b["status"] for b in boot if b["id"] == "triage"] == ["ok"]


def test_rules_from_nothing_to_invalid():
    paths = home()
    found = answer("triage", "flags")
    assert (found["flags"], found["errors"]) == ({}, [])
    file = paths.config_dir / "triage.toml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(actl("triage", "rules", "--example").stdout)
    assert [r["name"] for r in answer("triage", "rules")["rules"]] == [
        "idle-dirty",
        "stuck-working",
        "limit-reset",
    ]
    assert rules.STARTER in actl("triage", "rules", "--example").stdout
    file.write_text('[[rule]]\nname="x"\nwhen={gitdirty=true}\nflag="f"\n')
    done = actl("triage", "flags")
    assert done.returncode == 2 and "unknown predicate 'gitdirty'" in done.stderr


def test_the_fleet_tools_of_actl_mcp():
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
    done = actl("mcp", stdin=sent)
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
    done = actl("node", "call", "triage.facts", stdin=json.dumps(request) + "\n")
    last = done.stdout.strip().splitlines()[-1]
    assert last.startswith("ACTL-NODE 1 ")
    said = json.loads(last.removeprefix("ACTL-NODE 1 "))
    assert said["ok"] is True and said["result"] == {"facts": {}}


def test_disabled_leaves_the_base_working():
    paths = home()
    paths.config_file.write_text('[plugins]\ndisabled = ["triage"]\n')
    assert actl("triage", "flags").returncode == 2
    assert actl("ls").returncode == 0
