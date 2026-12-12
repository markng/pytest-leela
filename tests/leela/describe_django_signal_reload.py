"""Public-only railway fixture using real AppConfig startup and module eviction."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


def describe_django_signal_reload():
    @pytest.mark.parametrize("removed", [None, 0, 1, 2, 3, "serial"])
    @pytest.mark.parametrize("explicit_import", [False, True])
    def it_delivers_once_and_only_the_corresponding_control_fails(tmp_path, removed, explicit_import):
        pytest.importorskip("django")
        pytest.importorskip("pytest_django")
        app = tmp_path / "railway"
        app.mkdir()
        (app / "__init__.py").write_text("")
        (app / "apps.py").write_text(
            "from django.apps import AppConfig\n"
            "class RailwayConfig(AppConfig):\n"
            "    name = 'railway'\n"
            "    def ready(self):\n        from . import receivers\n"
        )
        (tmp_path / "observer.py").write_text("deliveries = []\nrows = []\nidentities = []\n")
        (app / "models.py").write_text(
            "import observer\nfrom django.db import models\n"
            "class Train(models.Model):\n    pass\n"
            "class Station(models.Model):\n    pass\n"
        )
        source = (
            "from django.dispatch import receiver\n"
            "from django.db.models.signals import post_save, post_delete\n"
            "from .models import Train, Station\nimport observer\n"
            "observer.identities.append(object())\n"
        )
        cases = [("post_save", "Train"), ("post_delete", "Train"),
                 ("post_save", "Station"), ("post_delete", "Station")]
        for i, (signal, model) in enumerate(cases):
            source += (f"@receiver({signal}, sender={model})\n"
                       f"def publish_{i}(**kwargs):\n    observer.deliveries.append({i})\n")
        (app / "receivers.py").write_text(source)
        (tmp_path / "settings.py").write_text(
            "SECRET_KEY = 'fictitious'\nINSTALLED_APPS = ['railway.apps.RailwayConfig']\n"
            "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}\n"
            "DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'\n"
        )
        (tmp_path / "pyproject.toml").write_text(
            '[tool.pytest-leela]\noperators = ["decorator"]\n'
        )
        (tmp_path / "pytest.ini").write_text("[pytest]\nDJANGO_SETTINGS_MODULE = settings\n")
        tests = (
            "import pytest\nimport observer\nfrom railway.models import Train, Station\n"
            + ("from railway import receivers\n" if explicit_import else "")
            + "def describe_publications():\n"
        )
        for i, (signal, model) in enumerate(cases):
            operation = f"{model}.objects.create()" if signal == "post_save" else "record.delete()"
            tests += (
                "    @pytest.mark.django_db\n"
                f"    def it_publishes_{i}():\n"
                f"        record = {model}.objects.create()\n"
                "        observer.deliveries.clear()\n"
                f"        {operation}\n"
                f"        count = observer.deliveries.count({i})\n"
                f"        observer.rows.append(({i}, count))\n"
                "        assert count == 1\n"
            )
        (tmp_path / "test_publications.py").write_text(tests)
        (tmp_path / "replay.py").write_text(
            (Path(__file__).parent / "fixtures/django_signal_replay.py").read_text()
        )
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"),
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                   PYTEST_PLUGINS="pytest_django.plugin,pytest_describe.plugin",
                   DJANGO_SETTINGS_MODULE="settings", PYTEST_ADDOPTS="")
        result = subprocess.run([sys.executable, "replay.py", str(removed)], cwd=tmp_path,
                                env=env, text=True, capture_output=True, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        if removed == "serial":
            assert "100.0%" in result.stdout, result.stdout


def describe_signal_transaction():
    @pytest.mark.parametrize("weak", [False, True])
    @pytest.mark.parametrize("uid", [None, "publication"])
    def it_restores_owned_receivers_on_crash_without_touching_others(monkeypatch, weak, uid):
        import types
        pytest.importorskip("django")
        from django.dispatch import Signal
        from pytest_leela.django_state import refresh_django_signals

        signal = Signal(use_caching=True)
        monkeypatch.setitem(sys.modules, "django.db.models.signals", types.SimpleNamespace(post_save=signal))
        calls = []
        class Sender:
            pass
        def old(**kwargs):
            calls.append("outer")
        old.__module__ = "reload_me"
        def unrelated(**kwargs):
            calls.append("unrelated")
        def fresh(**kwargs):
            calls.append("inner")
        fresh.__module__ = "reload_me"
        signal.connect(unrelated, sender=Sender, weak=False)
        signal.connect(old, sender=Sender, weak=weak, dispatch_uid=uid)
        prior = list(signal.receivers)
        signal.send(Sender)  # Warm sender cache with outer registration.
        calls.clear()
        with pytest.raises(RuntimeError, match="synthetic crash"):
            with refresh_django_signals(frozenset({"reload_me"}), lambda path: False):
                signal.connect(fresh, sender=Sender, weak=weak, dispatch_uid=uid)
                signal.send(Sender)
                assert calls == ["unrelated", "inner"]
                raise RuntimeError("synthetic crash")
        assert signal.receivers == prior
        calls.clear()
        signal.send(Sender)
        assert calls == ["unrelated", "outer"]


def describe_registration_ownership_boundaries():
    @pytest.mark.parametrize("retained", [False, True], ids=["evicted", "retained"])
    @pytest.mark.parametrize("inside", [False, True], ids=["outside", "inside"])
    @pytest.mark.parametrize("weak", [False, True], ids=["strong", "weak"])
    def it_only_discovers_evicted_project_registrations(monkeypatch, tmp_path, retained, inside, weak):
        import types
        pytest.importorskip("django")
        from django.dispatch import Signal
        from pytest_leela.django_state import refresh_django_signals

        signal = Signal()
        monkeypatch.setitem(sys.modules, "django.db.models.signals", types.SimpleNamespace(post_save=signal))
        project = tmp_path / "project"
        filename = (project if inside else tmp_path / "external") / "registration.py"
        module = types.ModuleType("boundary_registration")
        calls = []
        module.calls = calls
        exec(compile("def listener(**kwargs):\n    calls.append('registration')\n", str(filename), "exec"), module.__dict__)
        if retained:
            monkeypatch.setitem(sys.modules, module.__name__, module)
        else:
            monkeypatch.delitem(sys.modules, module.__name__, raising=False)
        def before(**kwargs):
            calls.append("before")
        def after(**kwargs):
            calls.append("after")
        signal.connect(before, weak=False)
        signal.connect(module.listener, weak=weak)
        signal.connect(after, weak=False)
        prior = list(signal.receivers)
        with refresh_django_signals(frozenset(), lambda path: Path(path).is_relative_to(project)):
            signal.send(sender=None)
            assert calls == (["before", "after"] if inside and not retained
                             else ["before", "registration", "after"])
        assert signal.receivers == prior
        calls.clear()
        signal.send(sender=None)
        assert calls == ["before", "registration", "after"]


def describe_registration_replay_hook():
    @pytest.mark.parametrize("weak", [False, True], ids=["strong", "weak"])
    def it_imports_an_evicted_registration_and_restores_the_original(monkeypatch, tmp_path, weak):
        import importlib
        import types
        pytest.importorskip("django")
        from django.dispatch import Signal
        from pytest_leela.django_state import refresh_django_signals

        signal = Signal()
        monkeypatch.setitem(sys.modules, "django.db.models.signals", types.SimpleNamespace(post_save=signal))
        state = types.ModuleType("replay_observer")
        state.signal, state.calls, state.generations = signal, [], []
        state.weak = weak
        monkeypatch.setitem(sys.modules, state.__name__, state)
        name = "hook_only_registration"
        (tmp_path / f"{name}.py").write_text(
            "import replay_observer as state\n"
            "generation = len(state.generations)\n"
            "state.generations.append(generation)\n"
            "def listener(**kwargs):\n    state.calls.append(generation)\n"
            "state.signal.connect(listener, weak=state.weak, dispatch_uid='listener')\n"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        def before(**kwargs):
            state.calls.append("before")
        def after(**kwargs):
            state.calls.append("after")
        signal.connect(before, weak=False)
        # Only startup imports registration directly. During refresh the hook
        # alone must import a new module and connect its actual listener.
        monkeypatch.delitem(sys.modules, name, raising=False)
        original = importlib.import_module(name)
        signal.connect(after, weak=False)
        prior = list(signal.receivers)
        sys.modules.pop(name)
        try:
            with refresh_django_signals(
                frozenset(), lambda path: Path(path).is_relative_to(tmp_path),
            ) as replay:
                signal.send(sender=None)
                assert state.calls == ["before", "after"]
                assert name not in sys.modules
                assert replay is not None
                replay.pytest_collection()
                assert state.generations == [0, 1]
                assert sys.modules[name] is not original
                assert sys.modules[name].listener is not original.listener
                state.calls.clear()
                signal.send(sender=None)
                assert state.calls == ["before", "after", 1]
            assert signal.receivers == prior
            state.calls.clear()
            signal.send(sender=None)
            assert state.calls == ["before", 0, "after"]
        finally:
            sys.modules.pop(name, None)
