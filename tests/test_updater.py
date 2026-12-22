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


# ---- release mode (frozen exe) ------------------------------------------------------
def release_json(tag="v0.2.0", sha=True):
    names = ["PoEMultiTool.exe"] + (["PoEMultiTool.exe.sha256"] if sha else [])
    return {"tag_name": tag, "body": "## What's changed\n* Add thing by @x in #1\n- Fix other\n",
            "assets": [{"name": n, "browser_download_url": f"https://x/{n}"} for n in names]}


def test_parse_version():
    assert updater.parse_version("v0.2.10") == (0, 2, 10)
    assert updater.parse_version("0.1.1-test") == (0, 1, 1)
    assert updater.parse_version("0.0.0+dev") == (0, 0, 0)
    assert updater.parse_version("junk") == ()
    assert updater.parse_version("v0.10.0") > updater.parse_version("v0.9.0")


def test_release_check(monkeypatch):
    monkeypatch.setattr(updater.version, "__version__", "0.1.0")
    monkeypatch.setattr(updater, "_fetch_json", lambda url: release_json())
    info = updater.check_release()
    assert info.version == "0.2.0" and info.behind == 1
    assert info.asset_url.endswith("PoEMultiTool.exe") and info.sha_url.endswith(".sha256")
    assert info.subjects == ["Add thing by @x in #1", "Fix other"]


def test_release_check_up_to_date(monkeypatch):
    monkeypatch.setattr(updater.version, "__version__", "0.2.0")
    monkeypatch.setattr(updater, "_fetch_json", lambda url: release_json())
    assert updater.check_release().behind == 0


def test_release_without_exe_is_an_error(monkeypatch):
    monkeypatch.setattr(updater.version, "__version__", "0.1.0")
    monkeypatch.setattr(updater, "_fetch_json", lambda url: {"tag_name": "v0.2.0", "assets": []})
    with pytest.raises(updater.UpdateError):
        updater.check_release()


@pytest.fixture
def frozen_exe(tmp_path, monkeypatch):
    exe = tmp_path / "app" / "PoEMultiTool.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"old")
    monkeypatch.setattr(updater, "exe_path", lambda: exe)
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path / "home"))
    return exe


def fake_download(payload: bytes, checksum: str):
    def dl(url, dest):
        dest.write_bytes(checksum.encode() + b"  PoEMultiTool.exe\n" if url.endswith(".sha256") else payload)
    return dl


def test_apply_release_swaps_exe(frozen_exe, monkeypatch):
    import hashlib
    monkeypatch.setattr(updater, "_download", fake_download(b"new", hashlib.sha256(b"new").hexdigest()))
    info = updater.UpdateInfo(behind=1, version="0.2.0", asset_url="u/PoEMultiTool.exe",
                              sha_url="u/PoEMultiTool.exe.sha256")
    updater.apply_release(info)
    assert frozen_exe.read_bytes() == b"new"
    assert frozen_exe.with_name("PoEMultiTool.exe.old").read_bytes() == b"old"
    assert not frozen_exe.with_name("PoEMultiTool.exe.new").exists()


def test_apply_release_rejects_bad_checksum(frozen_exe, monkeypatch):
    monkeypatch.setattr(updater, "_download", fake_download(b"new", "0" * 64))
    info = updater.UpdateInfo(behind=1, version="0.2.0", asset_url="u/PoEMultiTool.exe",
                              sha_url="u/PoEMultiTool.exe.sha256")
    with pytest.raises(updater.UpdateError):
        updater.apply_release(info)
    assert frozen_exe.read_bytes() == b"old"
    assert not frozen_exe.with_name("PoEMultiTool.exe.new").exists()


def test_apply_release_needs_checksum(frozen_exe):
    with pytest.raises(updater.UpdateError):
        updater.apply_release(updater.UpdateInfo(behind=1, version="0.2.0", asset_url="u"))


def test_swap_rolls_back_when_install_fails(tmp_path):
    target = tmp_path / "a.exe"
    target.write_bytes(b"old")
    with pytest.raises(updater.UpdateError):
        updater.swap_exe(tmp_path / "missing.new", target)
    assert target.read_bytes() == b"old"


def test_frozen_dispatch(monkeypatch):
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    seen = []
    monkeypatch.setattr(updater, "check_release", lambda: seen.append("check") or updater.UpdateInfo())
    monkeypatch.setattr(updater, "apply_release", lambda info: seen.append("apply"))
    updater.check()
    updater.apply(updater.UpdateInfo(behind=1))
    assert seen == ["check", "apply"]


def test_release_check_treats_missing_zeros_as_equal(monkeypatch):
    monkeypatch.setattr(updater, "_fetch_json", lambda url: release_json())     # tag v0.2.0
    monkeypatch.setattr(updater.version, "__version__", "0.2")
    assert updater.check_release().behind == 0
    monkeypatch.setattr(updater.version, "__version__", "0.1.9.9")
    assert updater.check_release().behind == 1


def test_check_while_busy_says_so(monkeypatch):
    import threading
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    started = []

    class Recorded(threading.Thread):
        def start(self):
            started.append(self)
            super().start()

    monkeypatch.setattr(updater.threading, "Thread", Recorded)
    u = updater.Updater()
    u.enabled = True
    told = threading.Event()
    u.busy.connect(told.set, type=Qt.DirectConnection)     # emitted from the check's thread
    u._lock.acquire()               # a check is already running
    try:
        u.check_now()
        assert told.wait(5)
    finally:
        u._lock.release()
        # The check's thread is still returning from the emit when told is set: let it finish
        # before u is freed (freeing it under the emit crashed the test run now and then).
        for t in started:
            t.join(5)
