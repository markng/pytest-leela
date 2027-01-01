"""Drive the shipped watch command against the actual Leela pytest plugin."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import signal
import subprocess
import sys
import time
from threading import Thread

import pytest


def describe_local_watch():
    @pytest.mark.skipif(os.name != "posix", reason="watch mode uses POSIX checkout locking")
    @pytest.mark.parametrize("entry", ["module", "cli", "config", "environment"])
    def it_runs_survivor_then_kill_and_suppresses_stale_results(tmp_path: Path, entry: str) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

        def put(path: str, content: str) -> None:
            dest = tmp_path / path
            incoming = dest.with_suffix(".save")
            incoming.write_text(content)
            incoming.replace(dest)

        git("init")
        (tmp_path / "src").mkdir()
        put("conftest.py", (
            "import os\nfrom pathlib import Path\n"
            "from pytest_leela.order_hints import OrderHints\n"
            "def pytest_configure(config):\n"
            "    assert not config.getoption('leela_watch', default=False)\n"
            "    assert '--leela-watch' not in config.invocation_params.args\n"
            "    assert '--leela-watch' not in config.getini('addopts')\n"
            "    assert 'PYTEST_ADDOPTS' not in os.environ\n"
            "    original = OrderHints.get\n"
            "    def audited(self, key, selected):\n"
            "        hint = original(self, key, selected)\n"
            "        if hint:\n"
            "            with Path('.git/order-hits').open('a') as log:\n"
            "                log.write(hint + '\\n')\n"
            "        return hint\n"
            "    OrderHints.get = audited\n"
        ))
        put("pytest.ini", "[pytest]\npythonpath = src\n")
        put("src/subject.py", "def positive(value):\n    return value > -1\n")
        test_header = (
            "from pathlib import Path\n"
            "import time\n"
            "from subject import positive\n\n"
            "def describe_positive():\n"
            "    def it_accepts_positive():\n"
            "        if Path('.git/hold').exists():\n"
            "            Path('.git/started').touch()\n"
            "            time.sleep(30)\n"
            "        assert positive(1)\n"
        )
        put("test_subject.py", test_header)
        put("src/unrelated.py", "def increment(value):\n    return value + 1\n")
        put("test_unrelated.py", "from unrelated import increment\nfrom pathlib import Path\n"
            "def describe_increment():\n    def it_increments():\n"
            "        with Path('.git/unrelated-calls').open('a') as log:\n            log.write('call\\n')\n"
            "        assert increment(1) == 2\n")
        git("add", ".")
        git("-c", "user.email=watch@example.test", "-c", "user.name=Watch Test", "commit", "-m", "base")
        package_parent = str(Path(__file__).resolve().parents[2] / "src")
        env = dict(os.environ, PYTHONPATH=package_parent)
        if entry == "module":
            command = [sys.executable, "-m", "pytest_leela.watch", "--source", "src",
                       "--interval", "0.04", "--debounce", "0.1"]
        else:
            command = [sys.executable, "-m", "pytest", "--target", "src", "--leela-optimize-order"]
            if entry == "cli":
                command.append("--leela-watch")
            elif entry == "config":
                put("pytest.ini", "[pytest]\npythonpath = src\naddopts = --leela-watch\n")
                git("add", "pytest.ini")
                git("-c", "user.email=watch@example.test", "-c", "user.name=Watch Test", "commit", "-m", "watch config")
            else:
                env["PYTEST_ADDOPTS"] = "--leela-watch"
        normal_env = dict(env)
        normal_env.pop("PYTEST_ADDOPTS", None)
        normal = [sys.executable, "-m", "pytest", "-o", "addopts=", "--leela", "--target", "src",
                  "--leela-optimize-order"]
        warm = subprocess.run(normal, cwd=tmp_path, env=normal_env, capture_output=True, text=True, timeout=30)
        assert warm.returncode == 1  # subject has genuine survivors
        cache = tmp_path / ".pytest_cache/d/leela/order-v2.json"
        warm_hints = json.loads(cache.read_text())
        assert warm_hints["version"] == 2 and warm_hints["hints"]
        with (tmp_path / "watch.stderr").open("w") as stderr:
            with subprocess.Popen(
                command,
                cwd=tmp_path,
                env=env,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                start_new_session=True,
            ) as process:
                assert process.stdout is not None
                states: Queue[dict] = Queue()

                def read() -> None:
                    assert process.stdout is not None
                    for line in process.stdout:
                        with (tmp_path / "watch-status.jsonl").open("a") as trace:
                            trace.write(line)
                        states.put(json.loads(line))

                reader = Thread(target=read, daemon=True)
                reader.start()

                def finished(scope: str) -> tuple[dict, list[dict]]:
                    begin = states.get(timeout=30)
                    result = states.get(timeout=30)
                    assert begin["watch"] == "running"
                    assert result["watch"] == "process-exited", result
                    assert result["scope"] == scope
                    assert result["selection_reason"] == ("tracked-source-diff" if scope == "diff" else "full-target-fallback")
                    assert result["run_id"] == begin["run_id"]
                    assert result["revision"] == begin["revision"]
                    rows = [json.loads(line) for line in Path(result["events"]).read_text().splitlines()]
                    assert all(row["schema_version"] == 2 for row in rows)
                    assert all(row["verdict"] in {"killed", "survived", "error", "timeout"} for row in rows)
                    return result, rows

                try:
                    _, initial = finished("full")
                    assert any(Path(row["file_path"]).name == "unrelated.py" for row in initial)
                    if entry != "module":
                        assert (tmp_path / ".git/order-hits").read_text().splitlines()
                    duplicate = subprocess.run(
                        [sys.executable, "-m", "pytest_leela.watch", "--source", "src"],
                        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5,
                    )
                    assert duplicate.returncode == 2
                    assert json.loads(duplicate.stdout)["error"] == "a watcher already owns this checkout"
                    before = (tmp_path / ".git/unrelated-calls").read_text().splitlines()
                    put("src/subject.py", "def positive(value):\n    return value > 0\n")
                    result, mutants = finished("diff")
                    after = (tmp_path / ".git/unrelated-calls").read_text().splitlines()
                    # Outer pytest observes all tests once; no unrelated inner reruns.
                    assert len(after) - len(before) == 1
                    assert mutants and all(Path(row["file_path"]).name == "subject.py" for row in mutants)
                    assert result["exit_code"] == 1
                    assert any(mutant["verdict"] == "survived" for mutant in mutants)
                    put("test_subject.py", test_header + "        assert not positive(0)\n        assert not positive(-1)\n")
                    result, mutants = finished("full")
                    assert result["exit_code"] == 0, mutants
                    assert mutants and all(mutant["verdict"] == "killed" for mutant in mutants)
                    if entry == "cli":
                        # A warm killer hint must never stand in for execution:
                        # weakening only tests makes the same source survive again.
                        put("test_subject.py", test_header)
                        result, mutants = finished("full")
                        assert result["exit_code"] == 1
                        assert any(row["verdict"] == "survived" for row in mutants)
                        put("test_subject.py", test_header + "        assert not positive(0)\n        assert not positive(-1)\n")
                        result, mutants = finished("full")
                        assert result["exit_code"] == 0
                        assert mutants and all(row["verdict"] == "killed" for row in mutants)
                        # Config edits reload configuration and widen beyond the
                        # affected source, even with no test/source edit this time.
                        put("pyproject.toml", '[tool.pytest-leela]\noperators = ["comparison"]\n')
                        result, mutants = finished("full")
                        assert result["exit_code"] == 0
                        assert mutants and all(Path(row["file_path"]).name == "subject.py" for row in mutants)
                        put("pyproject.toml", '[tool.pytest-leela]\noperators = ["comparison", "arithmetic"]\n')
                        result, mutants = finished("full")
                        assert result["exit_code"] == 0
                        assert any(Path(row["file_path"]).name == "unrelated.py" for row in mutants)
                    # A subsequent source edit must not hide the still-dirty test.
                    (tmp_path / ".git/hold").touch()
                    put("src/subject.py", "def positive(value):\n    return value > (0)\n")
                    began = states.get(timeout=10)
                    assert began["watch"] == "running" and began["scope"] == "full"
                    deadline = time.monotonic() + 10
                    while not (tmp_path / ".git/started").exists() and time.monotonic() < deadline:
                        time.sleep(0.04)
                    assert (tmp_path / ".git/started").exists()
                    (tmp_path / ".git/hold").unlink()
                    put("src/subject.py", "def positive(value):\n    return value >   0\n")
                    put("src/subject.py", "def positive(value):\n    return value >  0\n")
                    interrupted = states.get(timeout=5)
                    assert interrupted["watch"] == "superseded"
                    assert interrupted["run_id"] == began["run_id"]
                    assert not list((tmp_path / ".git/leela-watch").glob(f"{began['run_id']}.jsonl"))
                    result, _ = finished("full")
                    assert result["exit_code"] == 0
                    # Both rapid saves above must coalesce into this one run,
                    # not leave another invocation queued after completion.
                    with pytest.raises(Empty):
                        states.get(timeout=1.0)
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGINT)
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            os.killpg(process.pid, signal.SIGKILL)
                    reader.join(timeout=5)
                assert process.returncode == 130
        if entry != "module":
            assert "Mutation test order: optimized" in (tmp_path / "watch.stderr").read_text()
        watch_hints = json.loads(cache.read_text())
        assert warm_hints["hints"].items() <= watch_hints["hints"].items()
        if entry == "module":
            assert watch_hints == warm_hints  # no implicit ordering activation
        before_hits = (tmp_path / ".git/order-hits").read_text() if (tmp_path / ".git/order-hits").exists() else ""
        control = subprocess.run(normal, cwd=tmp_path, env=normal_env, capture_output=True, text=True, timeout=30)
        assert control.returncode == 0, control.stdout + control.stderr
        assert len((tmp_path / ".git/order-hits").read_text()) > len(before_hits)
        assert '"watch":' not in control.stdout
        assert json.loads(cache.read_text())["version"] == 2
        assert list(tmp_path.rglob("order-*.json")) == [cache]


def describe_local_watch_storage():
    def it_creates_private_artifacts_and_a_reusable_lock(tmp_path):
        from pytest_leela.watch import _private_directory, _lock

        directory = tmp_path / "artifacts"
        _private_directory(directory)
        assert directory.stat().st_mode & 0o777 == 0o700
        for _ in range(2):
            fd = _lock(directory / "lock")
            # bool is an int subclass accepted by os.close: a negated return
            # would close stdin, then stdout after the next open reuses fd 0.
            # Check ownership before giving the result to any descriptor API.
            assert type(fd) is int
            try:
                assert os.fstat(fd) == (directory / "lock").stat()
                assert (directory / "lock").stat().st_mode & 0o777 == 0o600
            finally:
                os.close(fd)

    @pytest.mark.parametrize("invalid", ["mode", "owner", "permissions", "links"])
    def it_rejects_each_invalid_lock_invariant_and_closes_the_descriptor(monkeypatch, invalid):
        import stat
        from types import SimpleNamespace
        from unittest.mock import Mock
        from pytest_leela import watch

        # All other invariants remain valid, so each rejection is independent.
        info = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=1000, st_nlink=1)
        if invalid == "mode":
            info.st_mode = stat.S_IFDIR | 0o600
        elif invalid == "owner":
            info.st_uid = 1001
        elif invalid == "permissions":
            info.st_mode |= 0o040
        else:
            info.st_nlink = 2
        fd = 12345  # Synthetic only: never pass this to a real descriptor API.
        opened = Mock(return_value=fd)
        inspected = Mock(return_value=info)
        closed = Mock()
        # Replace only the watch module's OS reference, not Python's shared os.
        monkeypatch.setattr(
            watch, "os",
            SimpleNamespace(
                open=opened, fstat=inspected, close=closed, getuid=lambda: 1000,
                O_CREAT=os.O_CREAT, O_RDWR=os.O_RDWR,
                O_NOFOLLOW=os.O_NOFOLLOW, O_NONBLOCK=os.O_NONBLOCK,
            ),
        )
        path = Path("synthetic-lock")

        with pytest.raises(ValueError, match="watch lock must be a private, owned regular file"):
            watch._lock(path)

        opened.assert_called_once_with(
            path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
        )
        inspected.assert_called_once_with(fd)
        closed.assert_called_once_with(fd)

    def it_rejects_shared_storage_permissions(tmp_path):
        from pytest_leela.watch import _private_directory

        directory = tmp_path / "artifacts"
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
        with pytest.raises(ValueError, match="private"):
            _private_directory(directory)


def describe_local_watch_arguments():
    @pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
    def it_rejects_nonpositive_or_nonfinite_polling(value):
        import argparse
        from pytest_leela.watch import _seconds

        with pytest.raises(argparse.ArgumentTypeError):
            _seconds(value)

    def it_rejects_the_checkout_root_as_source(tmp_path):
        subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
        result = subprocess.run(
            [sys.executable, "-m", "pytest_leela.watch", "--source", "."],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5,
        )
        assert result.returncode == 2
        assert "source subdirectory" in result.stderr
        assert not (tmp_path / ".git/leela-watch").exists()


def describe_pytest_watch_entry():
    def it_preserves_the_watch_interrupt_exit_code(monkeypatch):
        from types import SimpleNamespace
        from pytest_leela.plugin import pytest_cmdline_main
        from pytest_leela import watch

        monkeypatch.setattr(watch, "pytest_main", lambda config: 130)
        config = SimpleNamespace(getoption=lambda name, default=False: name == "leela_watch")
        assert pytest_cmdline_main(config) == 130

    @pytest.mark.parametrize("arguments", [[], ["--target", "src", "--target", "other"],
                                           ["--target", "src", "--diff", "HEAD"],
                                           ["--target", "src", "--collect-only"]])
    def it_rejects_ambiguous_or_incompatible_requests(tmp_path, arguments):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
        env.pop("PYTEST_ADDOPTS", None)
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "--leela-watch", *arguments],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10,
        )
        assert result.returncode == 4
        assert "--leela-watch" in result.stderr
        assert not (tmp_path / ".git/leela-watch").exists()

    def it_remains_disabled_for_normal_pytest_and_does_not_create_order_hints(tmp_path):
        (tmp_path / "test_control.py").write_text(
            "def describe_control():\n    def it_passes():\n        assert True\n"
        )
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
        env.pop("PYTEST_ADDOPTS", None)
        result = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=tmp_path,
                                env=env, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0
        assert "1 passed" in result.stdout
        assert '"watch":' not in result.stdout
        assert not list(tmp_path.rglob("order-*.json"))
