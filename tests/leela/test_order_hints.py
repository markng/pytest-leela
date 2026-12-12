"""Persistent hints are ordering advice, never reusable test outcomes."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.order_hints import MAX_BYTES, MAX_HINTS, VERSION, OrderHints, mutation_fingerprint
from pytest_leela.runner import (
    InnerSession, _OptimizeOrder, ProjectModuleScope, run_tests_for_mutant,
)

SOURCE = 'def add(x, y):\n    return x + y\n'


def mutant(root, number=0):
    point = next(p for p in find_mutation_points(SOURCE, str(root / 'calc.py'), 'calc')
                 if p.original_op == 'Add')
    return Mutant(point, 'Sub', number)


def test_fingerprint_stability_and_code_invalidation(tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    key = mutation_fingerprint(mutant(a), SOURCE, a)
    assert key == mutation_fingerprint(mutant(b, 999), SOURCE, b)
    assert key != mutation_fingerprint(mutant(a), SOURCE.replace('x + y', 'x + 1'), a)
    assert key != mutation_fingerprint(replace(mutant(a), replacement_op='Mult'), SOURCE, a)
    other = replace(mutant(a), point=replace(mutant(a).point, file_path=str(a / 'other.py')))
    assert key != mutation_fingerprint(other, SOURCE, a)
    assert mutation_fingerprint(mutant(a), SOURCE, b) is None


@pytest.mark.parametrize('content', [
    pytest.param(None, id='missing'),
    pytest.param('{broken', id='malformed-json'),
    pytest.param('[]', id='not-an-object'),
    pytest.param('{"version": 2}', id='missing-hints'),
    pytest.param('{"version": 1, "hints": {"bad": 4}}', id='old-version'),
    pytest.param('\udcff', id='invalid-utf8'),
])
def test_invalid_or_missing_is_cold(tmp_path, content):
    path = tmp_path / 'order.json'
    if content is not None:
        path.write_bytes(content.encode('utf-8', errors='surrogateescape'))
    hints = OrderHints(path, tmp_path)
    assert hints.get('a' * 64, ['test.py::test_a']) is None
    hints.record('a' * 64, 'test.py::test_a')
    hints.save()
    assert OrderHints(path, tmp_path).get('a' * 64, ['test.py::test_a']) == 'test.py::test_a'


@pytest.mark.parametrize(('size', 'accepted'), [
    pytest.param(1_048_576, True, id='exactly-one-mib'),
    pytest.param(1_048_577, False, id='one-byte-over'),
])
def test_read_cache_accepts_valid_json_only_through_one_mib(tmp_path, size, accepted):
    path = tmp_path / 'order.json'
    key, nodeid = 'a' * 64, 'test.py::test_a'
    payload = json.dumps({'version': 2, 'hints': {key: nodeid}}).encode()
    path.write_bytes(payload.ljust(size, b' '))
    assert path.stat().st_size == size

    assert OrderHints(path, tmp_path).get(key, [nodeid]) == (nodeid if accepted else None)


def test_invalid_cache_path_does_not_take_ownership_of_open_fd(tmp_path):
    # Non-Path inputs can supply __index__, which open() treats as an fd.
    path = MagicMock()
    path.exists.return_value = False
    path.stat.return_value.st_size = 0
    path.read_text.return_value = '{}'
    with (tmp_path / 'sentinel.txt').open('w+b') as sentinel:
        fd = os.dup(sentinel.fileno())
        path.parent.__index__.return_value = fd
        try:
            try:
                hints = OrderHints(path, tmp_path)
            finally:
                os.fstat(fd)
            assert not hints.writable
            assert hints.entries == {}
        finally:
            try:
                os.close(fd)
            except OSError:
                pass


def test_selection_invalidation_and_bounds(tmp_path):
    path = tmp_path / 'order.json'
    hints = OrderHints(path, tmp_path)
    for i in range(MAX_HINTS + 2):
        hints.record(f'{i:064x}', 'test.py::test_a')
    hints.save()
    assert len(hints.entries) == MAX_HINTS
    assert path.stat().st_size <= MAX_BYTES
    key = f'{MAX_HINTS:064x}'
    assert hints.get(key, ['test.py::test_other']) is None
    assert hints.get(key, None) is None
    hints.record(key, None)
    assert hints.get(key, ['test.py::test_a']) is None


def test_atomic_concurrent_snapshots_and_no_temporary_files(tmp_path):
    path = tmp_path / 'order.json'
    def write(i):
        hints = OrderHints(path, tmp_path)
        hints.record(f'{i:064x}', f'test.py::test_{i}')
        hints.save()
        assert json.loads(path.read_text())['version'] == VERSION
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    assert list(tmp_path.iterdir()) == [path]


def test_unwritable_and_failed_replace_are_cold(tmp_path, monkeypatch):
    path = tmp_path / 'order.json'
    hints = OrderHints(path, tmp_path)
    hints.record('a' * 64, 'test.py::test_a')
    hints.save()
    monkeypatch.setattr('pytest_leela.order_hints.os.access', lambda *args: False)
    cold = OrderHints(path, tmp_path)
    assert cold.entries == {}
    assert not cold.writable
    def fail(*args):
        raise OSError('read only')
    monkeypatch.setattr('pytest_leela.order_hints.os.replace', fail)
    hints.save()
    assert hints.entries == {}
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize('preferred,expected', [('slow', ['slow', 'fast', 'tie']),
                                               ('missing', ['fast', 'tie', 'slow'])])
def test_priority_exactly_once_and_rest_stable(preferred, expected):
    parent = object()
    items = [SimpleNamespace(nodeid=name, parent=parent) for name in ['fast', 'slow', 'tie']]
    hook = _OptimizeOrder({'fast': 1, 'tie': 1, 'slow': 9}, preferred).pytest_collection_modifyitems(items)
    next(hook)
    with pytest.raises(StopIteration):
        next(hook)
    assert [item.nodeid for item in items] == expected


def describe_real_order_hint():
    # pytest 7 splits exact selectors on "::", even inside parameter IDs.
    # Keep the values (real nodeids), but use replayable explicit IDs.
    @pytest.mark.parametrize('preferred,ran', [
        ('test_calc.py::describe_calc::it_kills', ['kill']),
        ('test_calc.py::describe_calc::it_survives', ['survive', 'kill']),
        ('test_calc.py::missing', ['survive', 'kill']),
        ('test_calc.py::describe_calc::it_survives', ['survive']),
    ], ids=['killer-first', 'killer-later', 'stale-hint', 'unselected-killer'])
    def it_executes_or_falls_back_without_duplicates(tmp_path, monkeypatch, preferred, ran):
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        (tmp_path / 'pytest.ini').write_text('[pytest]\n')
        (tmp_path / 'calc.py').write_text(SOURCE)
        (tmp_path / 'test_calc.py').write_text('''
from pathlib import Path
from calc import add

def describe_calc():
    def it_survives():
        with Path('ran').open('a') as f: f.write('survive\\n')
        assert add(2, 0) == 2

    def it_kills():
        with Path('ran').open('a') as f: f.write('kill\\n')
        assert add(2, 1) == 3
''')
        selection = ['test_calc.py::describe_calc::it_survives']
        if ran != ['survive']:
            selection.append('test_calc.py::describe_calc::it_kills')
        result = run_tests_for_mutant(mutant(tmp_path), {'calc': SOURCE},
            {'calc': str(tmp_path / 'calc.py')}, test_ids=selection,
            test_times=dict(zip(selection, [1, 2])), scope=ProjectModuleScope(str(tmp_path)),
            optimize_order=True, preferred_test=preferred)
        assert result.status == ('survived' if ran == ['survive'] else 'killed')
        assert result.verified_killing_test == (None if ran == ['survive'] else 'test_calc.py::describe_calc::it_kills')
        assert (tmp_path / 'ran').read_text().splitlines() == ran


def test_fresh_process_cli_cold_warm_stale_invalid_and_off(pytester):
    pytester.makeini('[pytest]')
    pytester.makepyprojecttoml('[tool.pytest-leela]\noperators = ["arithmetic"]\n')
    pytester.makeconftest('''
        import pytest

        @pytest.hookimpl(tryfirst=True)
        def pytest_sessionfinish(session, exitstatus):
            coverage = session.config.pluginmanager.get_plugin("leela-coverage")
            if coverage is not None:
                coverage.test_times.update({
                    "test_calc.py::test_fast": 0.01,
                    "test_calc.py::test_kill": 0.1,
                    "test_calc.py::test_multiply_fast": 0.02,
                    "test_calc.py::test_multiply_kill": 0.2,
                })
    ''')
    pytester.makepyfile(calc=SOURCE)
    pytester.makepyfile(test_calc='''
        from pathlib import Path
        from calc import add

        def note(name):
            with Path('ran').open('a') as f:
                f.write(f'{name}:{add(2, 1)}\\n')

        def test_fast():
            note('fast')
            assert add(0, 0) == 0

        def test_kill():
            note('kill')
            assert add(2, 1) == 3
    ''')
    cache = pytester.path / '.pytest_cache/d/leela/order-v2.json'
    count = 0

    def run(enabled=True, expected=2):
        nonlocal count
        count += 1
        (pytester.path / 'ran').unlink(missing_ok=True)
        event = f'events-{count}.jsonl'
        flags = ['--leela-optimize-order'] if enabled else []
        result = pytester.runpytest_subprocess('--leela', '--target=calc.py',
                                              f'--leela-jsonl={event}', *flags)
        assert result.ret == 0
        events = [json.loads(line) for line in (pytester.path / event).read_text().splitlines()]
        assert len(events) == expected
        assert all(e['verdict'] == 'killed' for e in events)
        return [line for line in (pytester.path / 'ran').read_text().splitlines()
                if not line.endswith((':3', ':6'))]

    cold = ['fast:1', 'kill:1', 'fast:2', 'kill:2']
    assert run() == cold
    saved = json.loads(cache.read_text())
    assert set(saved['hints'].values()) == {'test_calc.py::test_kill'}
    assert run() == ['kill:1', 'kill:2']
    for stale in ['test_calc.py::test_fast', 'test_calc.py::missing']:
        cache.write_text(json.dumps({**saved, 'hints': dict.fromkeys(saved['hints'], stale)}))
        assert run() == cold
    cache.write_text('{corrupt')
    assert run() == cold
    before = cache.read_bytes()
    run(enabled=False)
    assert cache.read_bytes() == before
    cache.unlink()
    run(enabled=False)
    assert not cache.exists()

    # A fresh process sees two new mutations in the same file, but still
    # actually executes the cached killer before the unchanged Add mutants.
    cache.write_text(json.dumps(saved))
    pytester.makepyfile(calc=SOURCE + "\n\ndef multiply(x, y):\n    return x * y\n")
    with (pytester.path / "test_calc.py").open("a") as test:
        test.write("""
from calc import multiply

def multiply_note(name):
    value = multiply(2, 3)
    with Path('ran').open('a') as out:
        out.write(f'{name}:{value}\\n')
    return value

def test_multiply_fast():
    multiply_note('new-fast')

def test_multiply_kill():
    assert multiply_note('new-kill') == 6
""")
    assert run(expected=4) == [
        'kill:1', 'kill:2', 'new-fast:5', 'new-kill:5',
        'new-fast:0', 'new-kill:0',
    ]
    help_result = pytester.runpytest_subprocess('--help')
    assert '--leela-optimize-order' in help_result.stdout.str()
    assert '--leela-fast-first' not in help_result.stdout.str()
    rejected = pytester.runpytest_subprocess('--leela-fast-first')
    assert rejected.ret == pytest.ExitCode.USAGE_ERROR


@pytest.mark.parametrize('kind', ['timeout', 'crash', 'exit', 'setup', 'error_exit', 'survived', 'call'])
def test_only_fresh_call_failure_is_hint_evidence(tmp_path, kind):
    session = InnerSession(None, ['test.py::test_a'], None, ProjectModuleScope())
    session.collector.total = 1
    session.collector.failed = ['test.py::test_a']
    if kind == 'timeout':
        session.timed_out.set()
    elif kind == 'crash':
        session.crash = 'crashed'
    elif kind == 'exit':
        session.collector.deliberate_exit = 'exit'
    elif kind == 'error_exit':
        session.exit_code = pytest.ExitCode.USAGE_ERROR
    elif kind in {'setup', 'survived'}:
        session.collector.failed = []
        if kind == 'setup':
            session.collector.errors = ['test.py::test_a']
    result = session.result_for(mutant(tmp_path))
    assert result.verified_killing_test == ('test.py::test_a' if kind == 'call' else None)


def test_unwritable_directory_does_not_read_hints(tmp_path, monkeypatch):
    path = tmp_path / 'order.json'
    def fail(*args, **kwargs):
        raise OSError('read only directory')
    def unexpected_read(*args, **kwargs):
        pytest.fail('unwritable cache must be cold without reading hints')
    monkeypatch.setattr('pytest_leela.order_hints.tempfile.NamedTemporaryFile', fail)
    monkeypatch.setattr(type(path), 'read_text', unexpected_read)
    hints = OrderHints(path, tmp_path)
    assert hints.entries == {}
    assert not hints.writable
    hints.save()
    assert not path.exists()


def test_same_file_edit_preserves_unrelated_cached_killer(tmp_path):
    path = str(tmp_path / "calc.py")
    initial = mutation_fingerprint(mutant(tmp_path), SOURCE, tmp_path)
    assert initial is not None
    cache = tmp_path / "hints.json"
    before = OrderHints(cache, tmp_path)
    before.record(initial, "test_calc.py::test_add")
    before.save()

    sibling = "def multiply(x, y):\n    return x * y\n\n"
    for edited in (sibling + SOURCE, SOURCE + "\n\n" + sibling):
        points = find_mutation_points(edited, path, "calc")
        old = Mutant(next(p for p in points if p.original_op == "Add"), "Sub", 90)
        new = Mutant(next(p for p in points if p.original_op == "Mult"), "Add", 0)
        warmed = OrderHints(cache, tmp_path)
        reloaded = mutation_fingerprint(old, edited, tmp_path)
        assert warmed.get(reloaded, ["test_calc.py::test_add"]) == "test_calc.py::test_add"
        assert warmed.get(mutation_fingerprint(new, edited, tmp_path), ["test_calc.py::test_add"]) is None
        assert warmed.get(reloaded, ["test_calc.py::test_multiply"]) is None


def test_class_body_mutation_uses_conservative_file_key(tmp_path):
    source = "class Box:\n    value = 1 + 2\n"

    def key(text):
        point = next(p for p in find_mutation_points(text, str(tmp_path/"calc.py"), "calc")
                     if p.original_op == "Add")
        return mutation_fingerprint(Mutant(point, "Sub", 0), text, tmp_path)

    assert key(source) != key(source + "\ndef unrelated():\n    return 0\n")


def test_duplicate_nested_method_name_uses_file_key(tmp_path):
    source = """class Box:
    if thing:
        def calc(self, x):
            return x + 1
    else:
        def calc(self, x):
            return x - 1
"""
    path = str(tmp_path / "calc.py")

    def key(text):
        point = next(p for p in find_mutation_points(text, path, "calc")
                     if p.original_op == "Add")
        return mutation_fingerprint(Mutant(point, "Sub", 0), text, tmp_path)

    assert key(source) != key(source + "\ndef unrelated():\n    return 0\n")


@pytest.mark.parametrize(("key", "test", "accepted"), [
    pytest.param("a" * 63, "test.py::test_a", False, id="short-hex-key"),
    pytest.param("a" * 65, "test.py::test_a", False, id="long-hex-key"),
    pytest.param("g" * 64, "test.py::test_a", False, id="nonhex-key"),
    pytest.param("a" * 64, "", False, id="empty-nodeid"),
    pytest.param("a" * 64, "x" * 4096, True, id="longest-nodeid"),
    pytest.param("a" * 64, "x" * 4097, False, id="overlong-nodeid"),
])
def test_cache_read_validates_key_and_nodeid_boundaries(tmp_path, key, test, accepted):
    path = tmp_path / "hints.json"
    path.write_text(json.dumps({"version": 2, "hints": {key: test}}))
    hints = OrderHints(path, tmp_path)
    assert hints.entries == ({key: test} if accepted else {})


def test_cache_reads_exactly_2048_entries(tmp_path):
    path = tmp_path / "hints.json"
    entries = {f"{i:064x}": f"test_x.py::test_{i}" for i in range(2048)}
    path.write_text(json.dumps({"version": 2, "hints": entries}))
    assert OrderHints(path, tmp_path).entries == entries


def test_record_requires_writable_cache_and_a_key(tmp_path, monkeypatch):
    path = tmp_path / "hints.json"
    writable = OrderHints(path, tmp_path)
    writable.record(None, "test.py::test_a")
    assert writable.entries == {}

    def read_only(*args, **kwargs):
        raise OSError("read-only fixture")

    monkeypatch.setattr("pytest_leela.order_hints.tempfile.NamedTemporaryFile", read_only)
    cold = OrderHints(path, tmp_path)
    assert not cold.writable
    cold.record("a" * 64, "test.py::test_a")
    assert cold.entries == {}


def test_record_retains_exact_maximum_and_drops_empty_ids(tmp_path):
    hints = OrderHints(tmp_path / "hints.json", tmp_path)
    key, nodeid = "a" * 64, "x" * 4096
    hints.record(key, nodeid)
    assert hints.get(key, [nodeid]) == nodeid
    hints.record(key, "")
    assert hints.entries == {}


def test_save_keeps_exact_byte_boundary_and_evicts_older_hint(tmp_path, monkeypatch):
    path = tmp_path / "hints.json"
    old, new = "a" * 64, "b" * 64
    first, second = "test.py::test_old", "test.py::test_new"
    hints = OrderHints(path, tmp_path)
    hints.record(old, first)
    hints.record(new, second)
    expected = {"version": 2, "hints": {new: second}}
    size = len(json.dumps(expected).encode())
    monkeypatch.setattr("pytest_leela.order_hints.MAX_BYTES", size)

    hints.save()

    assert path.stat().st_size == size
    assert json.loads(path.read_text()) == expected
    assert OrderHints(path, tmp_path).get(new, [second]) == second


@pytest.mark.parametrize(("enabled", "has_cache"), [
    pytest.param(True, False, id="ordering-without-cache"),
    pytest.param(False, True, id="disabled-ordering-with-cache"),
    pytest.param(True, True, id="ordering-with-cache"),
])
def test_engine_saves_cache_only_when_enabled_and_present(enabled, has_cache):
    from pytest_leela.engine import Engine

    cache = MagicMock(spec=OrderHints) if has_cache else None

    # This exercises finalization without nested pytest sessions, which can
    # reload the engine under a different import hook during the self-check.
    result = Engine(use_coverage=False).run([], optimize_order=enabled, order_hints=cache)

    assert result.mutants_tested == 0
    if has_cache and enabled:
        cache.save.assert_called_once_with()
    elif has_cache:
        cache.save.assert_not_called()


@pytest.mark.parametrize(("enabled", "has_cache"), [
    pytest.param(True, False, id="ordering-with-cache-provider-disabled"),
    pytest.param(False, True, id="ordering-disabled-with-cache-provider"),
    pytest.param(True, True, id="ordering-and-cache-provider-enabled"),
])
def test_cli_creates_hints_only_with_opt_in_and_cache(tmp_path, monkeypatch, enabled, has_cache):
    from pytest_leela.plugin import LeelaPlugin

    config = MagicMock(rootpath=tmp_path)
    config.getoption.side_effect = lambda key, default=None: {
        "leela_optimize_order": enabled,
    }.get(key, default)
    config.cache = MagicMock() if has_cache else None
    if has_cache:
        config.cache.mkdir.return_value = tmp_path
    session = MagicMock(config=config)
    target = tmp_path / "calc.py"
    target.write_text(SOURCE)
    monkeypatch.setattr(LeelaPlugin, "_resolve_target_files", lambda *a, **k: [str(target)])
    engine = MagicMock()
    engine.return_value.run.return_value = MagicMock(survived=[], errors=[])
    monkeypatch.setattr("pytest_leela.plugin.Engine", engine)
    monkeypatch.setattr("pytest_leela.plugin.format_terminal_report", lambda *a, **k: "report")

    LeelaPlugin(config).pytest_sessionfinish(session, exitstatus=0)

    engine.return_value.run.assert_called_once()
    hints = engine.return_value.run.call_args.kwargs["order_hints"]
    assert isinstance(hints, OrderHints) if enabled and has_cache else hints is None
    if has_cache:
        if enabled:
            config.cache.mkdir.assert_called_once_with("leela")
        else:
            config.cache.mkdir.assert_not_called()
