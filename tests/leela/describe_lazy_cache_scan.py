"""An unrelated stdlib lazy module must stay lazy during target coverage."""
import importlib.util
import sys
import types
import pytest

from pytest_leela.coverage_tracker import CoveragePlugin


def describe_unrelated_lazy_module():
    def it_does_not_execute_unrelated_lazy_code_during_coverage(tmp_path, monkeypatch):
        source = tmp_path / 'unrelated_lazy_dependency.py'
        source.write_text('raise RuntimeError("unrelated lazy module was executed")\n')
        name = '_leela_ticket_unrelated_lazy_dependency'
        spec = importlib.util.spec_from_file_location(name, source)
        spec.loader = importlib.util.LazyLoader(spec.loader)
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        lazy_type = type(module)
        plugin = CoveragePlugin({str(tmp_path / 'actual_target.py')})
        item = types.SimpleNamespace(nodeid='unrelated-lazy-module')
        try:
            plugin.pytest_runtest_setup(item)
            plugin.pytest_runtest_teardown(item, None)
        finally:
            plugin.tracer.stop()
        assert type(module) is lazy_type
        assert plugin.coverage_map.tests_for(str(source), 1) == set()


def describe_noninvoking_cache_scan():
    def it_bypasses_user_module_attribute_and_dictionary_hooks(tmp_path, monkeypatch):
        calls = []

        class UserModule(types.ModuleType):
            def __getattribute__(self, name):
                calls.append(name)
                raise AssertionError('attribute hook invoked')

            @property
            def __dict__(self):
                calls.append('__dict__')
                raise AssertionError('dictionary property invoked')

        module = UserModule('_leela_user_module')
        namespace = types.ModuleType.__dict__['__dict__'].__get__(module)
        target = str(tmp_path / 'target.py')
        namespace['__file__'] = target
        exec(compile(SOURCE, target, 'exec'), namespace)
        monkeypatch.setitem(sys.modules, '_leela_user_module', module)
        rate = namespace['rate']
        assert rate() == 10
        plugin = CoveragePlugin({target})
        item = types.SimpleNamespace(nodeid='subclass-hit')
        try:
            plugin.pytest_runtest_setup(item)
            assert rate() == 10
            assert (target, 4) not in plugin.tracer.lines_hit
            plugin.pytest_runtest_teardown(item, None)
        finally:
            plugin.tracer.stop()
        assert calls == []
        assert plugin.coverage_map.tests_for(target, 4) == {item.nodeid}
        assert rate.cache_info().hits == 1
        assert rate.cache_info().currsize == 1

    @pytest.mark.parametrize('lazy', [False, True], ids=['imported', 'lazy-target'])
    def it_finds_a_target_imported_and_warmed_during_the_test(tmp_path, monkeypatch, lazy):
        source = tmp_path / 'new_target.py'
        source.write_text(SOURCE)
        name = '_leela_new_target'
        spec = importlib.util.spec_from_file_location(name, source)
        if lazy:
            spec.loader = importlib.util.LazyLoader(spec.loader)
        module = importlib.util.module_from_spec(spec)
        plugin = CoveragePlugin({str(source)})
        item = types.SimpleNamespace(nodeid='new-target')
        try:
            plugin.pytest_runtest_setup(item)
            monkeypatch.setitem(sys.modules, name, module)
            spec.loader.exec_module(module)
            assert module.rate() == 10
            # Isolate teardown attribution from ordinary body line tracing.
            plugin.tracer.lines_hit.clear()
            assert module.rate() == 10
            assert (str(source), 4) not in plugin.tracer.lines_hit
            plugin.pytest_runtest_teardown(item, None)
        finally:
            plugin.tracer.stop()
        assert plugin.coverage_map.tests_for(str(source), 4) == {item.nodeid}
        assert module.rate.cache_info().hits == 1
        assert module.rate.cache_info().misses == 1
        assert module.rate.cache_info().currsize == 1


SOURCE = '''from functools import lru_cache
@lru_cache(None)
def rate():
    return 10
'''
