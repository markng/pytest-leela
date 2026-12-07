"""Preserve #79's exact metadata checks through the real mutating loader."""

import importlib
import sys

import pytest

from pytest_leela.import_hook import install_hook, remove_hook
from pytest_leela.models import Mutant, MutationPoint


@pytest.mark.parametrize(
    "fullname, filename, is_package",
    [
        ("leela_spec_probe.package", "leela_spec_probe/package/__init__.py", True),
        ("leela_spec_probe.module", "leela_spec_probe/module.py", False),
        ("leela_spec_probe.__init__", "leela_spec_probe/__init__.py", False),
        ("leela_top_level_probe", "leela_top_level_probe/__init__.py", True),
    ],
    ids=["nested-package", "ordinary-module", "initializer-alias", "top-level-package"],
)
def test_import_hook_package_metadata(
    tmp_path, monkeypatch, fullname, filename, is_package
):
    parent = fullname.rpartition(".")[0]
    if parent:
        package_dir = tmp_path / parent
        package_dir.mkdir()
        (package_dir / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    # Restore any module already present before this probe, including parents.
    for name in (parent, fullname):
        if name:
            monkeypatch.delitem(sys.modules, name, raising=False)
    path = tmp_path / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    source = "VALUE = 2 + 3\n"
    path.write_text(source)
    point = MutationPoint(
        file_path=str(path),
        module_name=fullname,
        lineno=1,
        col_offset=8,
        node_type="BinOp",
        original_op="Add",
        inferred_type=None,
    )
    mutant = Mutant(point=point, replacement_op="Sub", mutant_id=0)
    finder = install_hook({fullname: source}, mutant, {fullname: str(path)})
    try:
        module = importlib.import_module(fullname)
        assert module.VALUE == -1  # Prove the mutating loader executed the body.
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
        if parent:
            sys.modules.pop(parent, None)
