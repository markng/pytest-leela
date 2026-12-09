"""Public synthetic Celery regression: no worker, network, or provider."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


def describe_reused_celery_registry():
    @pytest.mark.parametrize("precomputed", [False, True], ids=["dynamic", "precomputed"])
    @pytest.mark.parametrize("reverse", [False, True], ids=["baseline-first", "mutant-first"])
    def it_executes_the_mutant_and_restores_prior_state(tmp_path, reverse, precomputed):
        pytest.importorskip("celery")
        (tmp_path / "probe_tasks.py").write_text(
            "from celery import shared_task\n"
            "@shared_task(name='public.synthetic.predicate')\n"
            "def predicate(value):\n"
            "    return value is None\n"
        )
        (tmp_path / "describe_probe.py").write_text(
            "from probe_tasks import predicate\n"
            "def describe_predicate():\n"
            "    def it_recognizes_none():\n"
            "        assert predicate.apply(args=(None,)).get() is True\n"
        )
        root = Path(__file__).resolve().parents[2]
        driver = Path(__file__).parent / "fixtures" / "celery_registry_replay.py"
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(root / "src"), str(tmp_path)]))
        result = subprocess.run(
            [sys.executable, str(driver), str(reverse), str(precomputed)], cwd=tmp_path, env=env,
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "in-process IsNot killed twice" in result.stdout

    def it_matches_the_independent_name_deduplication_control(tmp_path):
        pytest.importorskip("celery")
        control = '''
from celery import Celery, shared_task
from celery.app.registry import TaskRegistry
app = Celery("control", broker="memory://", backend="cache+memory://")
app.finalize()
source = "from celery import shared_task\\n@shared_task(name='public.control')\\ndef predicate(value):\\n    return value is None\\n"
namespace = {"__name__": "public_control"}
exec(source, namespace)
first = app._tasks["public.control"]
exec(source.replace("is None", "is not None"), namespace)
assert app._tasks["public.control"] is first
assert namespace["predicate"](None) is True  # stale body masks mutation
app._tasks = TaskRegistry()  # independent, disposable isolated-registry control
app.__dict__.pop("tasks", None)  # discard cached_property pointing at old registry
exec(source.replace("is None", "is not None"), namespace)
assert app._tasks["public.control"] is not first
assert namespace["predicate"](None) is False  # original assertion would kill
print("reused entry masks; isolated registry exposes IsNot")
'''
        result = subprocess.run([sys.executable, "-c", control], cwd=tmp_path,
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "isolated registry exposes IsNot" in result.stdout


def describe_selective_celery_transaction():
    def it_does_not_import_celery_when_absent(monkeypatch):
        from pytest_leela.celery_state import refresh_celery_tasks

        monkeypatch.delitem(sys.modules, "celery._state", raising=False)
        with refresh_celery_tasks(frozenset({"project.tasks"})):
            assert "celery._state" not in sys.modules
        assert "celery._state" not in sys.modules

    def it_restores_on_exception_without_resetting_unrelated_state(monkeypatch):
        from types import SimpleNamespace
        from pytest_leela.celery_state import refresh_celery_tasks

        original = type("Task", (), {"__module__": "project.tasks"})()
        other = object()
        registries = [{"target": original, "other": other} for _ in range(2)]
        apps = [SimpleNamespace(_tasks=registry, finalized=False) for registry in registries]
        fun = lambda: None
        fun.__module__ = "project.tasks"

        def finalizer(task_fun):
            return lambda app: task_fun()

        callback = finalizer(fun)
        unrelated_callback = lambda app: None
        callbacks = {callback, unrelated_callback}
        state = SimpleNamespace(_on_app_finalizers=callbacks, _get_active_apps=lambda: apps,
                                _tls=SimpleNamespace(current_app=apps[0]), default_app=apps[1])
        monkeypatch.setitem(sys.modules, "celery._state", state)
        with pytest.raises(RuntimeError, match="synthetic"):
            with refresh_celery_tasks(frozenset({"project.tasks"})):
                assert callbacks == {unrelated_callback}
                for registry in registries:
                    assert registry == {"other": other}
                    registry["target"] = type(original)()
                    registry["new-project"] = type(original)()
                    registry["new-unrelated"] = other
                callbacks.add(finalizer(fun))
                state._tls.current_app = None
                state.default_app = None
                raise RuntimeError("synthetic")
        assert callbacks == {callback, unrelated_callback}
        for app, registry in zip(apps, registries):
            assert app._tasks is registry
            assert registry == {"target": original, "other": other, "new-unrelated": other}
            assert registry["target"] is original
            assert app.finalized is False
        assert state._tls.current_app is apps[0]
        assert state.default_app is apps[1]
