"""Regression tests for bugs found in the second code-reading pass.

Each test failed on main before its fix.
"""
import shutil
import subprocess

import pytest

from agent_handover.backends import GitBackend
from agent_handover.checkpoint import Checkpoint
from agent_handover.engine import HandoverEngine, Step

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "memory").mkdir()
    (repo / "memory" / "note.md").write_text("v1", encoding="utf-8")
    return repo


# -- engine: crash after the last step but before complete() ------------------

def test_resume_with_all_steps_done_does_not_rerun_them(tmp_path):
    cp = Checkpoint(tmp_path / "cp.json")
    calls = []
    steps = [Step(n, lambda n=n: calls.append(n)) for n in ("a", "b")]
    # Simulate a crash between the last mark_done() and complete().
    cp.start(["a", "b"])
    cp.mark_done("a")
    cp.mark_done("b")

    executed = HandoverEngine(steps, cp).run()

    assert calls == []
    assert executed == []
    assert cp.load()["status"] == "completed"


# -- git backend: commit must only include the configured paths ----------------

@needs_git
def test_publish_does_not_commit_unrelated_staged_files(repo):
    (repo / "secret.txt").write_text("not for the handover", encoding="utf-8")
    git(repo, "add", "secret.txt")

    assert GitBackend(repo, paths=["memory"], push=False).publish("handover") is True

    committed = git(repo, "show", "--name-only", "--format=", "HEAD").split()
    assert committed == ["memory/note.md"]
    # the user's staged file is left staged, untouched
    assert git(repo, "diff", "--cached", "--name-only").split() == ["secret.txt"]
