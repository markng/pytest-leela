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


def describe_retained_celery_registrations():
    @pytest.fixture
    def state(monkeypatch):
        from types import SimpleNamespace

        apps = []
        state = SimpleNamespace(
            _on_app_finalizers=set(), _get_active_apps=lambda: apps,
            _tls=SimpleNamespace(current_app=None), default_app=None,
        )
        monkeypatch.setitem(sys.modules, "celery._state", state)
        return state, apps

    @pytest.mark.parametrize("loaded", [False, True], ids=["evicted", "loaded"])
    @pytest.mark.parametrize("covered", [False, True], ids=["unrelated-path", "project-path"])
    def it_only_rediscovers_evicted_project_functions(state, monkeypatch,
                                                     tmp_path, loaded, covered):
        from types import ModuleType, SimpleNamespace
        from pytest_leela.celery_state import refresh_celery_tasks

        celery, apps = state
        module_name = "public_synthetic_retained_tasks"
        filename = str(tmp_path / "retained_tasks.py")
        namespace = {"__name__": module_name}
        exec(compile("def run(self):\n    return 17\n", filename, "exec"), namespace)
        task = type("Task", (), {"__module__": module_name, "run": namespace["run"]})()
        registry = {"retained": task}
        apps.append(SimpleNamespace(_tasks=registry))
        if loaded:
            monkeypatch.setitem(sys.modules, module_name, ModuleType(module_name))
        else:
            monkeypatch.delitem(sys.modules, module_name, raising=False)

        def finalizer(fun):
            return lambda app: fun(app)

        callback = finalizer(namespace["run"])
        celery._on_app_finalizers.add(callback)
        def contains(path):
            return path == filename and covered

        with refresh_celery_tasks(frozenset(), contains):
            if not loaded and covered:
                assert registry == {}
                assert celery._on_app_finalizers == set()
            else:
                assert registry == {"retained": task}
                assert registry["retained"] is task
                assert celery._on_app_finalizers == {callback}
        assert registry == {"retained": task}
        assert registry["retained"] is task
        assert celery._on_app_finalizers == {callback}

    @pytest.mark.parametrize("collision", [False, True], ids=["unreplaced-owned", "replaced-unrelated"])
    def it_restores_prior_entries_when_either_ownership_or_name_was_touched(state, collision):
        from types import SimpleNamespace
        from pytest_leela.celery_state import refresh_celery_tasks

        _, apps = state
        owned_type = type("Task", (), {"__module__": "public.synthetic.tasks"})
        prior = object() if collision else owned_type()
        unrelated = object()
        registry = {"prior": prior, "unrelated": unrelated}
        app = SimpleNamespace(_tasks=registry)
        apps.append(app)
        with refresh_celery_tasks(frozenset({"public.synthetic.tasks"})):
            assert registry == ({"prior": prior, "unrelated": unrelated} if collision
                                else {"unrelated": unrelated})
            if collision:
                registry["prior"] = owned_type()
        assert app._tasks is registry
        assert registry == {"prior": prior, "unrelated": unrelated}
        assert registry["prior"] is prior
        assert registry["unrelated"] is unrelated
