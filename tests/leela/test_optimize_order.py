"""Opt-in mutant ordering and terminal reporting controls."""

from types import SimpleNamespace

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import InnerSession, ProjectModuleScope, _OptimizeOrder, run_tests_for_mutant


@pytest.fixture(autouse=True)
def isolated_project_roots(tmp_path, pytester):
    # Keep nested sandbox projects independent of the checkout's pytest root.
    (tmp_path / 'pytest.ini').write_text('[pytest]\n')
    pytester.makeini('[pytest]')


def test_optimize_order_keeps_all_items_and_stable_ties():
    parent = object()
    items = [SimpleNamespace(nodeid=name, parent=parent) for name in (
        'missing', 'slow', 'tie_b', 'tie_a', 'invalid', 'missing_again', 'zero', 'negative',
    )]
    original = items.copy()
    ordering = _OptimizeOrder({'slow': 8, 'tie_a': 1, 'tie_b': 1, 'invalid': float('nan'),
                           'zero': 0.0, 'negative': -1.0})
    hook = ordering.pytest_collection_modifyitems(items)
    next(hook)
    assert items == original
    with pytest.raises(StopIteration):
        next(hook)
    assert items == [original[i] for i in (6, 2, 3, 1, 0, 4, 5, 7)]


@pytest.mark.parametrize(('enabled', 'selected', 'timed', 'expected'), [
    (False, True, True, False),
    (True, False, True, False),
    (True, True, False, False),
    (True, True, True, True),
])
def test_mutant_optimize_order_requires_opt_in_selection_and_timings(
    monkeypatch, enabled, selected, timed, expected,
):
    nodeid = 'test_calc.py::test_a'
    recorded = []

    def fake_main(args, *, plugins):
        recorded.extend(plugins)
        return pytest.ExitCode.OK

    monkeypatch.setattr(pytest, 'main', fake_main)
    session = InnerSession(
        object(), [nodeid] if selected else None, None, ProjectModuleScope(),
        test_times={nodeid: 0.0} if timed else None, optimize_order=enabled,
    )
    session._run_pytest()
    assert session.crash is None
    assert bool(recorded)
    assert any(isinstance(plugin, _OptimizeOrder) for plugin in recorded) is expected


def test_optimize_order_preserves_parent_runs_and_parameter_barriers():
    first, second = object(), object()
    items = [SimpleNamespace(nodeid=name, parent=parent, callspec=call) for name, parent, call in (
        ('slow', first, None), ('fast', first, None), ('param', first, object()),
        ('after', first, None), ('other', second, None), ('return', first, None),
    )]
    hook = _OptimizeOrder({'slow': 9, 'fast': 2, 'param': 0, 'after': 1,
                       'other': 0, 'return': 0}).pytest_collection_modifyitems(items)
    next(hook)
    with pytest.raises(StopIteration):
        next(hook)
    assert [item.nodeid for item in items] == ['fast', 'slow', 'param', 'after', 'other', 'return']


@pytest.mark.parametrize('global_sort', [True, False])
def test_module_fixture_setup_count(pytester, global_sort):
    pytester.makeconftest('''
        import pytest
        from pathlib import Path
        from pytest_leela.runner import _OptimizeOrder

        times = {
            'test_a.py::test_one': 3, 'test_a.py::test_two': 1,
            'test_b.py::test_one': 4, 'test_b.py::test_two': 2,
        }

        @pytest.fixture(scope='module', autouse=True)
        def setup(request):
            with Path('setups.txt').open('a') as log:
                log.write(request.module.__name__ + '\\n')
    ''' + ('''
        def pytest_collection_modifyitems(items):
            items.sort(key=lambda item: times[item.nodeid])
    ''' if global_sort else '''
        pytest_collection_modifyitems = _OptimizeOrder(times).pytest_collection_modifyitems
    '''))
    pytester.makepyfile(
        test_a='def test_one(): pass\ndef test_two(): pass',
        test_b='def test_one(): pass\ndef test_two(): pass',
    )
    result = pytester.runpytest_subprocess('-v', '-p', 'no:cacheprovider')
    result.assert_outcomes(passed=4)
    setups = (pytester.path / 'setups.txt').read_text().splitlines()
    assert setups == (['test_a', 'test_b'] * 2 if global_sort else ['test_a', 'test_b'])
    output = result.stdout.str()
    assert output.index('test_a.py::test_two PASSED') < output.index('test_a.py::test_one PASSED')


@pytest.mark.parametrize('warm', [False, True])
@pytest.mark.parametrize('failure_phase', ['setup', 'call', 'causal', 'unchanged', 'single'])
def test_optimize_order_skips_call_controls_but_keeps_setup_controls(tmp_path, monkeypatch, failure_phase, warm):
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    source = 'def neutral(value, zero):\n    return value + zero\n'
    target = tmp_path / 'neutral_target.py'
    target.write_text(source)
    tests = '''\
import pytest
from neutral_target import neutral

@pytest.fixture(scope='module')
def shared():
    return []

@pytest.fixture
def prepared(shared):
    if not shared:
        raise RuntimeError('ambient setup requires prior test')

def test_prepare(shared):
    shared.append(neutral(1, 0))
    assert shared == [1]

def test_consume(prepared):
    assert neutral(2, 0) == 2
'''
    if failure_phase == 'call':
        tests = tests.replace('def test_consume(prepared):', 'def test_consume(shared):\n    assert shared, "ambient call requires prior test"')
    elif failure_phase in {'causal', 'unchanged', 'single'}:
        tests = tests.replace('def test_consume(prepared):', 'def test_consume():')
        tests = tests.replace('neutral(2, 0) == 2', 'neutral(2, 1) == 3')
    (tmp_path / 'test_neutral.py').write_text(tests)
    point = next(p for p in find_mutation_points(source, str(target), 'neutral_target')
                 if p.node_type == 'BinOp' and p.original_op == 'Add')
    first, second = 'test_neutral.py::test_prepare', 'test_neutral.py::test_consume'
    selected = [second] if failure_phase == 'single' else [first, second]
    timings = {first: 1.0, second: 2.0} if failure_phase == 'unchanged' else {first: 2.0, second: 1.0}
    common = dict(test_ids=selected, test_dir=str(tmp_path), test_times=timings,
                  scope=ProjectModuleScope(str(tmp_path)))
    args = Mutant(point, 'Sub', 0), {'neutral_target': source}, {'neutral_target': str(target)}
    ordinary = run_tests_for_mutant(*args, **common)
    calls = []
    main = pytest.main

    def observe(argv, *, plugins):
        calls.append('mutant' if '-x' in argv else 'clean')
        return main(argv, plugins=plugins)

    monkeypatch.setattr(pytest, 'main', observe)
    ordered = run_tests_for_mutant(
        *args, **common, optimize_order=True, preferred_test=second if warm else None,
    )
    assert calls == (['mutant', 'clean'] if failure_phase == 'setup' else ['mutant'])
    if failure_phase in {'causal', 'unchanged', 'single'}:
        assert ordinary.status == ordered.status == 'killed'
        assert ordered.killing_test == second
    elif failure_phase == 'call':
        # The unchanged arithmetic survives, but the reordered test fails
        # because its preparation test has not run. This is the opt-in risk.
        assert ordinary.status == 'survived'
        assert ordered.status == 'killed'
        assert ordered.killing_test == second
    else:
        assert ordinary.status == 'survived'
        assert ordered.status == 'error', ordered
        assert 'control run also failed' in (ordered.error or '')
        assert ordered.verified_killing_test is None


@pytest.mark.parametrize('enabled', [False, True])
def test_optimize_order_summary_once_without_changing_outer_order(pytester, enabled):
    pytester.makepyfile(calc='def double(x):\n    return x * 2')
    pytester.makepyfile(test_calc='''
        from calc import double

        def test_first():
            assert double(0) == 0

        def test_second():
            assert double(3) == 6
    ''')
    flags = ['--leela-optimize-order'] if enabled else []
    result = pytester.runpytest_subprocess(
        '-v', '--leela', '--target', 'calc.py', '-p', 'no:cacheprovider',
        '--leela-html', 'report.html', '--leela-jsonl', 'events.jsonl', *flags,
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=2)
    output = result.stdout.str()
    assert output.count('Mutation test order:') == 1
    expected = (
        'optimized (cached killer first when available, then timing; requires order-independent tests)'
        if enabled
        else 'standard (optimization off; enable with --leela-optimize-order)'
    )
    label = f'Mutation test order: {expected}'
    assert label in output
    report = (pytester.path / 'report.html').read_text(encoding='utf-8')
    assert report.count(f'<span id="optimize-order-ordering">{label}</span>') == 1
    assert output.index('test_calc.py::test_first PASSED') < output.index('test_calc.py::test_second PASSED')


def test_optimize_order_moves_whole_files_within_package_fixture_boundaries(pytester):
    (pytester.path / 'pkg_a').mkdir()
    (pytester.path / 'pkg_b').mkdir()
    for package in ('pkg_a', 'pkg_b'):
        (pytester.path / package / '__init__.py').touch()
        (pytester.path / package / 'conftest.py').write_text("""
import pytest
from pathlib import Path

@pytest.fixture(scope='package', autouse=True)
def package_setup():
    with Path('packages.txt').open('a') as log:
        log.write(Path(__file__).parent.name + '\\n')
""")
        for name in ('test_a', 'test_b'):
            (pytester.path / package / f'{name}.py').write_text(
                'def test_one(): pass\ndef test_two(): pass\n'
            )
    pytester.makeconftest("""
        import pytest
        from pathlib import Path
        from pytest_leela.runner import _OptimizeOrder

        times = {
            f'{package}/{name}.py::test_{test}': duration
            for package, name, first, second in [
                ('pkg_a', 'test_a', 11, 1), ('pkg_a', 'test_b', 3, 2),
                ('pkg_b', 'test_a', 1, 0), ('pkg_b', 'test_b', 1, 0),
            ]
            for test, duration in [('one', first), ('two', second)]
        }
        pytest_collection_modifyitems = _OptimizeOrder(times).pytest_collection_modifyitems

    """)
    result = pytester.runpytest_subprocess('-v', '-p', 'no:cacheprovider')
    result.assert_outcomes(passed=8)
    output = result.stdout.str()
    order = ('pkg_a/test_b', 'pkg_a/test_a', 'pkg_b/test_a', 'pkg_b/test_b')
    expected = [f'{module}.py::test_{name} PASSED'
                for module in order for name in ('two', 'one')]
    assert [output.index(name) for name in expected] == sorted(output.index(name) for name in expected)
    assert (pytester.path / 'packages.txt').read_text().splitlines() == ['pkg_a', 'pkg_b']


@pytest.mark.parametrize('split_module', [False, True])
def test_optimize_order_does_not_move_files_across_fixture_barriers(pytester, split_module):
    if split_module:
        pytester.makepyfile(test_b='def test_one(): pass\ndef test_two(): pass')
    else:
        pytester.makepyfile(test_b="""
            import pytest

            @pytest.fixture(scope='module', params=[1, 2])
            def value(request):
                return request.param

            def test_one(value): pass
            def test_two(value): pass
        """)
    pytester.makepyfile(test_a='def test_one(): pass', test_c='def test_one(): pass')
    pytester.makeconftest("""
        import pytest
        from pytest_leela.runner import _OptimizeOrder

        @pytest.hookimpl(tryfirst=True)
        def pytest_collection_modifyitems(items):
            if SPLIT:
                items[:] = [items[i] for i in (1, 0, 2, 3)]
            before = list(items)
            times = {item.nodeid: 10 - i for i, item in enumerate(items)}
            hook = _OptimizeOrder(times).pytest_collection_modifyitems(items)
            next(hook)
            next(hook, None)
            assert items == before
    """.replace('SPLIT', repr(split_module)))
    result = pytester.runpytest_subprocess('-v', '-p', 'no:cacheprovider')
    result.assert_outcomes(passed=4 if split_module else 6)


def test_optimize_order_reorders_real_file_collectors_inside_the_mutant(pytester):
    # Run the ordering hook in this process: a subprocess otherwise imports
    # the unchanged runner and cannot distinguish live ordering mutants.
    for package in ("pkg_a", "pkg_b"):
        (pytester.path / package).mkdir()
        (pytester.path / package / "__init__.py").touch()
    (pytester.path / "pkg_a/test_slow.py").write_text(
        "class TestGroup:\n    def test_case(self): pass\n"
    )
    (pytester.path / "pkg_a/test_fast.py").write_text("def test_case(): pass\n")
    (pytester.path / "pkg_b/test_faster.py").write_text("def test_case(): pass\n")
    items, _ = pytester.inline_genitems(
        "pkg_a/test_slow.py", "pkg_a/test_fast.py", "pkg_b/test_faster.py"
    )
    original = [item.nodeid for item in items]
    assert original == [
        "pkg_a/test_slow.py::TestGroup::test_case",
        "pkg_a/test_fast.py::test_case",
        "pkg_b/test_faster.py::test_case",
    ]
    times = dict(zip(original, (30, 10, 1), strict=True))
    hook = _OptimizeOrder(times).pytest_collection_modifyitems(items)
    next(hook)
    next(hook, None)
    assert [item.nodeid for item in items] == [original[1], original[0], original[2]]


def test_optimize_order_keeps_distinct_adjacent_file_barriers_inside_the_mutant(pytester):
    pytester.makepyfile(
        test_left="def test_left(): pass",
        test_right="def test_right(): pass",
        test_split="def test_a(): pass\ndef test_b(): pass",
        test_param="""
            import pytest

            @pytest.fixture(scope="module", params=[1, 2])
            def fixture(request):
                return request.param

            def test_parameter(fixture): pass
        """,
    )
    collected, _ = pytester.inline_genitems(
        "test_left.py", "test_param.py", "test_split.py", "test_right.py"
    )
    by_id = {item.nodeid: item for item in collected}
    # A custom collector need not have a Python-module ancestor (e.g. a
    # different plugin collecting its own items).
    custom = SimpleNamespace(nodeid="custom.item", parent=object())
    items = [
        by_id["test_left.py::test_left"],
        by_id["test_param.py::test_parameter[1]"],
        by_id["test_param.py::test_parameter[2]"],
        custom,
        by_id["test_split.py::test_a"],
        by_id["test_right.py::test_right"],
        by_id["test_split.py::test_b"],
    ]
    before = items.copy()
    times = {item.nodeid: duration for item, duration in zip(items, (40, 100, 50, 30, 20, 10, 1), strict=True)}
    hook = _OptimizeOrder(times).pytest_collection_modifyitems(items)
    next(hook)
    next(hook, None)
    assert items == before
