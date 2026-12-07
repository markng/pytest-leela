"""A top-level initializer has no dotted parent component to index."""

import importlib
import sys

import pytest

from pytest_leela.import_hook import install_hook, remove_hook
from pytest_leela.models import Mutant, MutationPoint


@pytest.mark.parametrize("name", ["leela_top_level_probe", "__init__"])
def test_import_hook_top_level_initializer(tmp_path, monkeypatch, name):
    is_package = name != "__init__"
    directory = tmp_path / name if is_package else tmp_path
    directory.mkdir(exist_ok=True)
    path = directory / "__init__.py"
    source = "VALUE = 2 + 3\n"
    path.write_text(source)
    monkeypatch.syspath_prepend(str(tmp_path))
    # Preserve any existing standalone initializer imported by the test session.
    monkeypatch.delitem(sys.modules, name, raising=False)
    point = MutationPoint(
        file_path=str(path), module_name=name, lineno=1, col_offset=8,
        node_type="BinOp", original_op="Add", inferred_type=None,
    )
    mutant = Mutant(point=point, replacement_op="Sub", mutant_id=0)
    finder = install_hook({name: source}, mutant, {name: str(path)})
    try:
        module = importlib.import_module(name)
        assert module.VALUE == -1  # The real mutating loader executed the body.
        assert module.__spec__.origin == str(path)
        if is_package:
            assert module.__spec__.submodule_search_locations == [str(directory)]
            assert module.__path__ == [str(directory)]
            assert module.__package__ == name
        else:
            assert module.__spec__.submodule_search_locations is None
            assert not hasattr(module, "__path__")
            assert module.__package__ == ""
    finally:
        remove_hook(finder)
        sys.modules.pop(name, None)
