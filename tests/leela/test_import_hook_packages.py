"""Package metadata must follow both the filename and the import name."""

import importlib
import sys

import pytest

from pytest_leela.import_hook import install_hook, remove_hook
from pytest_leela.models import Mutant, MutationPoint


@pytest.mark.parametrize(
    "name, filename, is_package",
    [
        ("package", "package/__init__.py", True),
        ("__init__", "__init__.py", False),
        ("module", "module.py", False),
    ],
    ids=["package", "initializer-alias", "ordinary-module"],
)
def test_import_hook_package_metadata(tmp_path, monkeypatch, name, filename, is_package):
    parent = "leela_spec_probe"
    package_dir = tmp_path / parent
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    fullname = f"{parent}.{name}"
    path = package_dir / filename
    path.parent.mkdir(exist_ok=True)
    source = "VALUE = 2 + 3\n"
    path.write_text(source)
    point = MutationPoint(
        file_path=str(path), module_name=fullname, lineno=1, col_offset=8,
        node_type="BinOp", original_op="Add", inferred_type=None,
    )
    mutant = Mutant(point=point, replacement_op="Sub", mutant_id=0)
    finder = install_hook({fullname: source}, mutant, {fullname: str(path)})
    try:
        module = importlib.import_module(fullname)
        assert module.VALUE == -1  # Prove the real mutating loader handled the import.
        assert module.__spec__.origin == str(path)
        if is_package:
            assert module.__spec__.submodule_search_locations == [str(path.parent)]
            assert module.__path__ == [str(path.parent)]
            assert module.__package__ == fullname
        else:
            assert module.__spec__.submodule_search_locations is None
            assert not hasattr(module, "__path__")
            assert module.__package__ == parent
    finally:
        remove_hook(finder)
        sys.modules.pop(fullname, None)
        sys.modules.pop(parent, None)
