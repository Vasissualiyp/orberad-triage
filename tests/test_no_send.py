"""A rule never acts on an agent, and nothing here reaches into the parts of core that would."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "actl_triage"
ACTS = {"send", "kill", "answer", "set_user_fields", "delete", "start"}
TARGETS = {"agents", "hosts.route", "route"}
FORBIDDEN = tuple(f"agentctl_core.{part}" for part in ("web", "cli", "auth", "tui", "mcp"))


def dotted(node) -> str:
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


def trees():
    for path in SRC.rglob("*.py"):
        yield path, ast.walk(ast.parse(path.read_text()))


def test_no_call_acts_on_an_agent():
    found = []
    for path, nodes in trees():
        for node in nodes:
            acts = isinstance(node, ast.Attribute) and node.attr in ACTS
            if acts and dotted(node.value) in TARGETS:
                found.append(f"{path.name}:{node.lineno} {dotted(node)}")
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("agentctl_core"):
                found += [
                    f"{path.name}: {a.name}" for a in node.names if a.name in ACTS | {"route"}
                ]
    assert found == []


def test_no_forbidden_import():
    found = []
    for path, nodes in trees():
        for node in nodes:
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
            found += [f"{path.name}: {n}" for n in names if n.startswith(FORBIDDEN)]
    assert found == []
