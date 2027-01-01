"""Compare model mutation verdicts with fresh Django processes."""

import os
from pathlib import Path
import subprocess
import sys
from textwrap import dedent

import pytest


def describe_django_model_isolation():
    @pytest.fixture
    def shop(tmp_path):
        pytest.importorskip("pytest_django")
        (tmp_path / "pytest.ini").write_text("[pytest]\nDJANGO_SETTINGS_MODULE=settings\n")
        (tmp_path / "settings.py").write_text(dedent("""\
            SECRET_KEY = "test"
            INSTALLED_APPS = ["shop"]
            DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
        """))
        app = tmp_path / "shop"
        app.mkdir()
        (app / "__init__.py").touch()
        (app / "labels.py").write_text("from .models import Item\n")
        (app / "models.py").write_text(dedent("""\
            from typing import TYPE_CHECKING
            from django.db import models
            if TYPE_CHECKING:
                from . import labels

            class Item(models.Model):
                def total(self, units, extra):
                    return units + extra
        """))
        (tmp_path / "test_shop.py").write_text(dedent("""\
            import pytest
            from django.apps import apps
            from shop.models import Item

            def describe_shop():
                @pytest.mark.django_db
                def it_uses_the_registered_item():
                    assert apps.get_app_config("shop").models_module.Item is Item
                    item = Item.objects.create()
                    assert item.total(3, 0) == 3
        """))
        return tmp_path

    @pytest.fixture
    def env():
        return dict(
            os.environ, DJANGO_SETTINGS_MODULE="settings",
            PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"),
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="",
            PYTEST_PLUGINS="pytest_django.plugin,pytest_describe.plugin",
        )

    def it_matches_fresh_trials_in_both_orders(shop, env):
        model = shop / "shop/models.py"
        original = model.read_text()
        for before, after, expected in (
            ("if TYPE_CHECKING:", "if not TYPE_CHECKING:", "ImportError"),
            ("units + extra", "units - extra", "1 passed"),
            ("units + extra", "units * extra", "1 failed"),
        ):
            model.write_text(original.replace(before, after))
            fresh = subprocess.run(
                [sys.executable, "-B", "-m", "pytest", "-q"], cwd=shop, env=env,
                capture_output=True, text=True, timeout=60,
            )
            assert expected in fresh.stdout + fresh.stderr, fresh
        model.write_text(original)
        run = subprocess.run(
            [sys.executable, "-B", "-c", _REPLAY], cwd=shop, env=env,
            capture_output=True, text=True, timeout=90,
        )
        assert run.returncode == 0, run.stdout + run.stderr

    def _cli(shop, env, *targets):
        args = [arg for target in targets for arg in ("--target", target)]
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "pytest_leela.plugin", "--leela",
             *args, "--leela-optimize-order", "-q"],
            cwd=shop, env=env, capture_output=True, text=True, timeout=90,
        )

    def it_excludes_registered_siblings_from_the_live_import_hook(tmp_path, monkeypatch):
        from importlib import import_module
        from types import ModuleType
        from unittest.mock import patch

        from pytest_leela.ast_analysis import find_mutation_points
        from pytest_leela.models import Mutant

        # Exercise the live runner: a subprocess or a cached package attribute
        # can give us the unmutated version during Leela's own self-check.
        runner = import_module("pytest_leela.runner")
        models = ModuleType("shop.models")
        monkeypatch.setitem(sys.modules, models.__name__, models)
        monkeypatch.setattr(
            runner, "_django_registry_module_names", lambda: frozenset({models.__name__})
        )
        source = "fee = 2 + 1\n"
        path = str(tmp_path / "pricing.py")
        point = next(
            p for p in find_mutation_points(source, path, "pricing") if p.original_op == "Add"
        )
        (tmp_path / "test_fee.py").write_text(
            "def describe_pricing():\n"
            "    def it_adds_the_fee():\n"
            "        from pricing import fee\n"
            "        assert fee == 3\n"
        )
        with patch.object(runner, "install_hook", wraps=runner.install_hook) as install:
            result = runner.run_tests_for_mutant(
                Mutant(point, "Sub", 0), {"pricing": source, models.__name__: ""},
                {"pricing": path}, test_dir=str(tmp_path), known_user_modules=frozenset(),
            )
        assert install.call_args.args[0] == {"pricing": source}
        assert sys.modules[models.__name__] is models
        assert result.status == "killed", result

    def it_keeps_model_identity_when_a_sibling_is_also_targeted(shop, env):
        (shop / "shop/pricing.py").write_text("def fee(a, b): return a + b\n")
        with (shop / "test_shop.py").open("a") as test:
            test.write("        from shop.pricing import fee\n        assert fee(2, 0) == 2\n")
        run = _cli(shop, env, "shop/models.py", "shop/pricing.py")
        assert "Add -> Sub: survived" in run.stdout, run.stdout
        assert run.stdout.count("SURVIVED") == 2, run.stdout
        assert "mutant error" not in run.stdout

    def it_rejects_a_clean_failure_in_the_fresh_interpreter(shop, env):
        # An environment difference between the original and a spawned
        # interpreter is not proof a mutant was killed.
        with (shop / "test_shop.py").open("a") as test:
            test.write("        import multiprocessing\n        assert multiprocessing.parent_process() is None\n")
        run = _cli(shop, env, "shop/models.py")
        assert "tests do not pass with no mutation applied" in run.stdout, run.stdout
        assert "completed mutant" not in run.stdout

    def it_confirms_an_import_failure_only_after_a_clean_database_control(shop, env):
        # Loading models from the initial conftest exercises an early exit
        # before pytest-django would normally unblock database access.
        (shop / "conftest.py").write_text("from shop.models import Item\n")
        model = shop / "shop/models.py"
        model.write_text(model.read_text().replace(
            "if TYPE_CHECKING:",
            "from pathlib import Path\n"
            "if TYPE_CHECKING:\n"
            "    with Path('sequence').open('a') as stream:\n"
            "        stream.write('X')",
        ))
        with (shop / "test_shop.py").open("a") as test:
            test.write(
                "        with open('sequence', 'a') as stream:\n"
                "            stream.write('D')\n"
            )
        run = _cli(shop, env, "shop/models.py")
        assert "condition -> negate_condition: killed" in run.stdout, run.stdout
        assert "XDX" in (shop / "sequence").read_text()
        assert "Add -> Sub: survived" in run.stdout

    def it_does_not_score_a_worker_that_exits_without_a_verdict(shop, env):
        model = shop / "shop/models.py"
        model.write_text(model.read_text().replace("from . import labels", "import os; os._exit(9)"))
        run = _cli(shop, env, "shop/models.py")
        assert "mutant error id=0" in run.stdout, run.stdout
        assert "Add -> Sub: survived" in run.stdout, run.stdout

    def it_mutates_a_model_through_the_cli(shop, env):
        run = _cli(shop, env, "shop/models.py")
        assert run.returncode == 1, run.stdout + run.stderr
        assert "3/4 killed" in run.stdout
        assert "condition -> negate_condition: killed" in run.stdout
        assert "Add -> Sub: survived" in run.stdout
        assert "Add -> Mult: killed" in run.stdout
        assert "fresh Django interpreters" in run.stdout


_REPLAY = """
from pathlib import Path
import django
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import run_tests_for_mutant

django.setup()
from shop.models import Item
name = "shop.models"
path = str(Path("shop/models.py").resolve())
source = Path(path).read_text()
points = {p.original_op: p for p in find_mutation_points(source, path, name)}
mutants = [Mutant(points["condition"], "negate_condition", 0),
           Mutant(points["Add"], "Sub", 1), Mutant(points["Add"], "Mult", 2)]
verdicts = []
for mutant in mutants + mutants[::-1]:
    trial = run_tests_for_mutant(mutant, {name: source}, {name: path}, test_ids=["test_shop.py"])
    print(mutant.mutant_id, trial.status, trial.error, trial.killing_test)
    verdicts.append(trial.status)
assert verdicts == ["killed", "survived", "killed"] * 2, verdicts
from shop.models import Item as after
assert after is Item
"""
