"""Cache attribution requires BOTH a Python function and target source identity."""

import functools
import sys
import types

import pytest

from pytest_leela.coverage_tracker import CoveragePlugin


def describe_target_cache_boundaries():
    @pytest.mark.parametrize("kind", ["foreign-function", "callable-object"])
    def it_excludes_reexported_or_nonfunction_bodies_without_clearing_them(
        tmp_path, monkeypatch, kind
    ):
        target = str(tmp_path / "subject.py")
        foreign = str(tmp_path / "other" / "subject.py")
        module = types.ModuleType("cache_boundary_subject")
        module.__file__ = target
        exec(compile("def local():\n    return 10\n", target, "exec"), module.__dict__)
        local_body = module.local
        module.local = functools.lru_cache(None)(local_body)
        module.alias = module.local
        namespace = {}
        exec(compile("def foreign():\n    return 99\n", foreign, "exec"), namespace)
        if kind == "foreign-function":
            body = namespace["foreign"]
        else:
            class Callable:
                # A callable may expose code-like metadata, but is not a
                # Python function whose executable body can be attributed.
                __code__ = local_body.__code__

                def __call__(self):
                    return 99

            body = Callable()
        module.reexport = functools.lru_cache(None)(body)
        monkeypatch.setitem(sys.modules, module.__name__, module)
        assert module.local() == 10
        assert module.reexport() == 99
        before = module.reexport.cache_info()
        plugin = CoveragePlugin({target})

        # A re-export in a target module is not sufficient. Neither is a
        # non-function carrying a target-looking __code__ attribute.
        assert plugin._target_caches() == {module.local: local_body}
        item = types.SimpleNamespace(nodeid="warm-boundary")
        plugin.pytest_runtest_setup(item)
        try:
            assert module.local() == 10
            assert module.reexport() == 99
            assert (target, 2) not in plugin.tracer.lines_hit
        finally:
            plugin.pytest_runtest_teardown(item, None)
        assert plugin.coverage_map.tests_for(target, 2) == {item.nodeid}
        assert plugin.coverage_map.tests_for(foreign, 2) == set()
        after = module.reexport.cache_info()
        assert after.hits == before.hits + 1
        assert after.misses == before.misses
        assert after.currsize == before.currsize == 1
        assert module.local.cache_info().hits == 1
