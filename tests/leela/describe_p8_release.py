"""Opt-in installed-package characterization, not external corpus conformance.

LEELA_P8_EXTERNAL=1 python -m pytest -q tests/leela/describe_p8_release.py
Requires separately installed toolz/sqlparse. Watchdog expiry is a test failure,
never a measured Leela timeout or kill.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest


def _bounded_worker(command, cwd, env, seconds):
    # File-backed output avoids pipes held open by grandchildren. The process
    # group contains descendants even if the worker exits/crashes first.
    with (cwd / "worker.log").open("w") as log:
        worker = subprocess.Popen(command, cwd=cwd, env=env, stdout=log,
                                  stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return worker.wait(timeout=seconds)
        finally:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait(timeout=5)


def describe_installed_package_boundaries():
    @pytest.mark.skipif(os.environ.get("LEELA_P8_EXTERNAL") != "1",
                        reason="opt-in installed package probes")
    @pytest.mark.skipif(os.name != "posix", reason="POSIX process-group watchdog")
    @pytest.mark.parametrize("case", ["partition_all", "token_index"])
    def it_completes_the_native_mutant_and_clean_controls(tmp_path, case):
        root = Path(__file__).resolve().parents[2]
        # Override allows testing the release wheel instead of src/.
        package = os.environ.get("LEELA_P8_PACKAGE", str(root / "src"))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), package]),
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1",
                   PYTEST_PLUGINS="pytest_describe.plugin")
        command = [sys.executable, str(root / "scripts/p8_worker.py"), case]
        try:
            rc = _bounded_worker(command, tmp_path, env, 20)
        except subprocess.TimeoutExpired:
            pytest.fail("watchdog expired: non-completing worker, NOT a kill", pytrace=False)
        assert rc == 0, (tmp_path / "worker.log").read_text()
        result = json.loads((tmp_path / "result.json").read_text())
        assert result["baseline"] == result["post_control"] == "passed"
        assert result["source_unchanged"] and result["error"] is None
        assert isinstance(result["id"], int)
        assert result["status"] == ("timeout" if case == "partition_all" else "killed")
        rows = [json.loads(row) for row in (tmp_path / "observed.jsonl").read_text().splitlines()]
        if case == "partition_all":
            assert result["killing_test"] == "<timeout>"
            assert result["verified_killing_test"] is None
            assert 5 <= result["seconds"] < 15
            assert rows == ["start", [1, 2], [3], "done",
                            "start", [1, 2], "start", [1, 2], [3], "done"]
        else:
            assert result["killing_test"] == result["verified_killing_test"]
            assert rows == [[2, 2], [0, -1], [2, 2]]


def describe_probe_containment():
    @pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
    @pytest.mark.parametrize("mode", ["exit_zero", "exit_nonzero", "watchdog"])
    def it_reaps_the_worker_and_terminates_its_descendants(tmp_path, mode):
        command = [sys.executable, "-c", '''
import os, subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
Path("child.pid").write_text(str(child.pid))
if sys.argv[1] == "watchdog":
    time.sleep(60)
os._exit(23 if sys.argv[1] == "exit_nonzero" else 0)
''', mode]
        if mode == "watchdog":
            with pytest.raises(subprocess.TimeoutExpired):
                _bounded_worker(command, tmp_path, os.environ.copy(), 1)
        else:
            rc = _bounded_worker(command, tmp_path, os.environ.copy(), 5)
            assert rc == (23 if mode == "exit_nonzero" else 0)
        # Linux may retain an orphan zombie until PID 1 reaps it; a zombie is
        # terminated, not a running descendant. Bound the observation too.
        import time
        pid = int((tmp_path / "child.pid").read_text())
        status = Path(f"/proc/{pid}/stat")
        if not Path("/proc/self/stat").exists():
            return  # process-group signal still applies on other POSIX hosts
        for _ in range(100):
            if not status.exists() or status.read_text().split()[2] == "Z":
                break
            time.sleep(0.01)
        else:
            pytest.fail(f"descendant {pid} is still running")
