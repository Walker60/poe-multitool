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


def test_installs_changed_dependencies(repos, monkeypatch):
    origin, _ = repos
    commit(origin, "pyproject.toml", '[project]\ndependencies = ["PySide6>=6.6", "requests"]\n', "deps")
    real_run, pip_calls = subprocess.run, []

    def fake_run(args, **kw):
        if args[0] == "git":
            return real_run(args, **kw)
        pip_calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(updater.subprocess, "run", fake_run)
    updater.apply()
    assert len(pip_calls) == 1 and pip_calls[0][-2:] == ["PySide6>=6.6", "requests"]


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
