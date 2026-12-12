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
