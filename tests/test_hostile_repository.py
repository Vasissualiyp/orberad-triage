"""What a repository's own configuration, or the environment of the caller, could make git start.
Every way leaves a mark in the same file; no mark may appear."""

import os
import sys

import pytest

from conftest import git, repo
from orberad_triage import facts, gitrun, worktrees


@pytest.fixture
def trap(tmp_path):
    """(a program that leaves a mark and passes its input on, the mark)."""
    marker, program = tmp_path / "ran", tmp_path / "trap.sh"
    program.write_text(f"#!/bin/sh\necho x >>{marker}\nexec cat\n")
    program.chmod(0o755)
    return program, marker


def look(path) -> dict:
    """All that the plugin asks git about a directory."""
    worktrees._counts(str(path))
    worktrees._common(str(path))
    return facts.local_git(str(path), True)


@pytest.mark.parametrize("name", ["plain", "with.dot", "with=sign", "With Space"])
@pytest.mark.parametrize("kind", ["clean", "process"])
def test_a_filter_of_the_repository_is_not_started(rt, tmp_path, trap, name, kind):
    path = repo(tmp_path, "r")
    # any attribute name git can match; the names it cannot are harmless
    (path / ".git" / "info").mkdir(exist_ok=True)
    (path / ".git" / "info" / "attributes").write_text(f"*.txt filter={name}\n")
    git(path, "config", f"filter.{name}.{kind}", str(trap[0]))
    git(path, "config", f"filter.{name}.required", "true")
    (path / "a.txt").write_text("two\n")  # as long as before: git has to read it
    assert look(path)["dirty"] is True
    assert not trap[1].exists()


def test_a_filter_of_one_worktree_or_an_included_file(rt, tmp_path, trap):
    path = repo(tmp_path, "r")
    (path / ".gitattributes").write_text("*.txt filter=one\n*.md filter=two\n")
    (path / "b.md").write_text("one\n")
    git(path, "add", ".")
    git(path, "commit", "-m", "more")
    git(path, "config", "extensions.worktreeConfig", "true")
    git(path, "config", "--worktree", "filter.one.clean", str(trap[0]))
    (tmp_path / "more.conf").write_text(f'[filter "two"]\n\tclean = {trap[0]}\n')
    git(path, "config", "include.path", str(tmp_path / "more.conf"))
    for name in ("a.txt", "b.md"):
        (path / name).write_text("two\n")
    assert look(path)["dirty"] is True
    assert not trap[1].exists()


def test_a_filter_of_the_person_still_counts(rt, tmp_path, trap):
    """One of the account's own config is the person's choice (large files, for example)."""
    path = repo(tmp_path, "r")
    git(path, "config", "--global", "filter.mine.clean", "tr b a")
    (path / ".gitattributes").write_text("*.txt filter=mine\n")
    (path / "a.txt").write_text("aaa\n")
    git(path, "add", ".")
    git(path, "commit", "-m", "filtered")
    (path / "a.txt").write_text("bab\n")
    assert look(path)["dirty"] is False


def test_hooks_and_the_monitor_are_not_started(rt, tmp_path, trap):
    path = repo(tmp_path, "r")
    hooks = path / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in ("post-index-change", "query-watchman", "post-checkout", "reference-transaction"):
        (hooks / name).symlink_to(trap[0])
    git(path, "config", "core.fsmonitor", str(trap[0]))
    os.utime(path / "a.txt", (1, 1))  # the index would be refreshed
    look(path)
    assert not trap[1].exists()


def test_a_partial_clone_does_not_ask_its_remote(rt, tmp_path, trap):
    path = repo(tmp_path, "r")
    for name, value in (
        ("core.repositoryFormatVersion", "1"),
        ("extensions.partialClone", "far"),
        ("remote.far.promisor", "true"),
        ("remote.far.url", f"ext::{trap[0]}"),
        ("protocol.ext.allow", "always"),
    ):
        git(path, "config", name, value)
    for name in git(path, "rev-parse", "HEAD^{tree}", "HEAD:a.txt").split():
        (path / ".git" / "objects" / name[:2] / name[2:]).rename(tmp_path / name)
    (path / "a.txt").write_text("changed\n")
    look(path)
    assert not trap[1].exists()


def test_the_callers_git_variables_do_not_count(rt, tmp_path, trap, monkeypatch):
    path = repo(tmp_path, "r")
    trace = tmp_path / "trace"
    conf = tmp_path / "caller.conf"
    conf.write_text(f"[core]\n\tfsmonitor = {trap[0]}\n")
    for name, value in {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.fsmonitor",
        "GIT_CONFIG_VALUE_0": str(trap[0]),
        "GIT_CONFIG_PARAMETERS": f"'core.fsmonitor'='{trap[0]}'",
        "GIT_CONFIG_GLOBAL": str(conf),
        "GIT_TRACE2_EVENT": str(trace),
        "GIT_TRACE": str(trace),
        "GIT_OBJECT_DIRECTORY": str(tmp_path),
        "GIT_NAMESPACE": "x",
    }.items():
        monkeypatch.setenv(name, value)
    (path / "a.txt").write_text("changed\n")
    assert look(path)["dirty"] is True
    assert not trap[1].exists() and not trace.exists()


def test_a_flood_of_changes_is_bounded(rt, tmp_path, monkeypatch):
    path = repo(tmp_path, "r")
    monkeypatch.setattr(gitrun, "OUTPUT_MAX", 1000)
    for number in range(100):
        (path / f"{number:020d}").write_text("x")
    git(path, "add", ".")
    assert facts.local_git(str(path), True)["dirty"] is None
    assert sys.getsizeof(gitrun.git(path, "status")) < 1000
