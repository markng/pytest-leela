"""Behavioral regressions for registry dependency discovery (no Django needed)."""

import importlib
import sys
import types

from pytest_leela.runner import _package_reference_names, _referenced_closure


def test_plain_module_has_no_package_binding_filter(tmp_path, monkeypatch):
    # A regular module's references are authoritative, even if its source is
    # available and does not mention a binding added at runtime.
    source = tmp_path / "models.py"
    source.write_text("class Registered: pass\n")
    models = types.ModuleType("_plain_models")
    models.__file__ = str(source)
    helper = types.ModuleType("_plain_models.helper")
    models.helper = helper
    monkeypatch.setitem(sys.modules, models.__name__, models)
    monkeypatch.setitem(sys.modules, helper.__name__, helper)

    # None means "do not filter", not a truthy flag or an empty name set.
    assert _package_reference_names(models) is None
    assert _referenced_closure(
        frozenset({models.__name__}), {models.__name__, helper.__name__}
    ) == {models.__name__, helper.__name__}


def test_single_component_dynamic_child_name_keeps_dependency(tmp_path, monkeypatch):
    package = tmp_path / "_literal_registry"
    package.mkdir()
    (package / "__init__.py").write_text(
        "from importlib import import_module\n"
        "CHILD = 'helpers'\n"
        "import_module(f'.{CHILD}', __name__)\n"
    )
    (package / "helpers.py").write_text("class Mixin: pass\n")
    (package / "ordinary.py").write_text("VALUE = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    saved_modules = dict(sys.modules)
    try:
        parent = importlib.import_module("_literal_registry")
        helper = sys.modules["_literal_registry.helpers"]
        ordinary = importlib.import_module("_literal_registry.ordinary")
        assert parent.helpers is helper
        assert parent.ordinary is ordinary

        names = _package_reference_names(parent)
        assert names is not None
        assert "helpers" in names
        pinned = _referenced_closure(
            frozenset({parent.__name__}),
            {parent.__name__, helper.__name__, ordinary.__name__},
        )
        assert pinned == {parent.__name__, helper.__name__}
    finally:
        for name in set(sys.modules) - saved_modules.keys():
            if name == "_literal_registry" or name.startswith("_literal_registry."):
                sys.modules.pop(name, None)
