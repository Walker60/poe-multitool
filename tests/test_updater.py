import subprocess
from pathlib import Path

import pytest

from multitool.core import updater


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def commit(repo: Path, name: str, text: str, msg: str):
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """An 'origin' working repo, and a clone of it that plays the installed app."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    commit(origin, "pyproject.toml", '[project]\ndependencies = ["PySide6>=6.6"]\n', "init")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    monkeypatch.setattr(updater, "ROOT", clone)
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path / "home"))
    return origin, clone


def test_up_to_date(repos):
    assert updater.check().behind == 0


def test_detects_and_applies_update(repos):
    origin, clone = repos
    commit(origin, "a.txt", "1", "Add feature A")
    commit(origin, "b.txt", "2", "Fix bug B")
    info = updater.check()
    assert info.behind == 2
    assert info.subjects == ["Fix bug B", "Add feature A"]
    updater.apply()
    assert (clone / "b.txt").read_text() == "2"
    assert updater.check().behind == 0


NEW_DEPS = '[project]\ndependencies = ["PySide6>=6.6", "requests"]\n'


@pytest.fixture
def pip_calls(monkeypatch):
    """Fake pip (git still runs for real). Set `.fail = True` to make installs fail."""
    real_run = subprocess.run

    class Calls(list):
        fail = False
    calls = Calls()

    def fake_run(args, **kw):
        if args[0] == "git":
            return real_run(args, **kw)
        calls.append(args)
        return subprocess.CompletedProcess(args, 1 if calls.fail else 0, "", "boom")
    monkeypatch.setattr(updater.subprocess, "run", fake_run)
    return calls


def test_installs_changed_dependencies(repos, pip_calls):
    origin, _ = repos
    commit(origin, "pyproject.toml", NEW_DEPS, "deps")
    updater.apply()
    assert pip_calls == []                       # nothing installed while the app is running
    assert updater.pending_deps_file().exists()
    updater.install_pending_deps()
    assert len(pip_calls) == 1 and pip_calls[0][-2:] == ["PySide6>=6.6", "requests"]
    assert not updater.pending_deps_file().exists()


def test_unchanged_dependencies_install_nothing(repos, pip_calls):
    origin, _ = repos
    commit(origin, "a.txt", "1", "code only")
    updater.apply()
    assert not updater.pending_deps_file().exists()
    updater.install_pending_deps()
    assert pip_calls == []


def test_failed_install_is_retried_by_next_update(repos, pip_calls):
    origin, _ = repos
    commit(origin, "pyproject.toml", NEW_DEPS, "deps")
    updater.apply()
    pip_calls.fail = True
    with pytest.raises(updater.UpdateError):
        updater.install_pending_deps()
    assert updater.pending_deps_file().exists()
    updater.apply()                              # retry: the pull is a no-op, deps look unchanged
    pip_calls.fail = False
    updater.install_pending_deps()
    assert len(pip_calls) == 2 and not updater.pending_deps_file().exists()


SUBJECT = "Fix 🐛 – trade"   # emoji byte 0x90 is undefined in cp1252


def test_non_ascii_commit_subjects(repos):
    origin, _ = repos
    commit(origin, "a.txt", "1", SUBJECT)
    assert updater.check().subjects == [SUBJECT]


def test_no_upstream_is_an_error(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    monkeypatch.setattr(updater, "ROOT", tmp_path)
    with pytest.raises(updater.UpdateError):
        updater.check()


def test_launcher_finds_root_and_python(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "launcher", Path(__file__).resolve().parents[1] / "scripts" / "launcher.py")
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    (tmp_path / "multitool").mkdir()
    (tmp_path / "multitool" / "__init__.py").write_text("")
    sub = tmp_path / "dist"
    sub.mkdir()
    assert launcher.find_root(sub) == tmp_path
    fake = tmp_path / "pyw.exe"
    fake.write_text("")
    (sub / "launcher.cfg").write_text(str(fake))
    assert launcher.find_python(tmp_path, sub) == str(fake)
