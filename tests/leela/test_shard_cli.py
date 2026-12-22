import json
import subprocess
import sys
from collections import Counter


def describe_shard_cli():
    def it_shared_plan_keeps_exact_occurrences_and_verdicts(pytester):
        pytester.makepyfile(
            calc='def value(x):\n    return x + 2 + 0\n\ndef other(x):\n    return x * 2',
            test_calc='from calc import value, other\n\ndef describe_calc():\n    def it_value():\n        assert value(2) == 4\n\n    def it_other():\n        assert other(0) == 0',
            test_unrelated='def describe_unrelated():\n    def it_passes():\n        assert True',
        )
        pytester.makeini('[pytest]')
        config = pytester.path / 'pyproject.toml'
        config.write_text('[tool.pytest-leela]\nfail_on_error=true\n')
        helper = pytester.path / 'helper.py'
        helper.write_text('OFFSET = 0\n')
        test = pytester.path / 'test_calc.py'
        test.write_text('from helper import OFFSET\n' + test.read_text().replace('== 4', '== 4 + OFFSET'))
        args = ('--target', 'calc.py', '-q', '--basetemp', str(pytester.path.with_name(pytester.path.name + '-runtime')))

        def run(*flags):
            return pytester.run(sys.executable, '-m', 'pytest', *args, *flags, timeout=12)

        def rows(name):
            records = [json.loads(line) for line in (pytester.path / name).read_text().splitlines()]
            for row in records:
                row.pop('wall_time_seconds')
            return records

        assert run('--leela-write-plan=plan.json', '--leela-shard-count=2').ret == 0
        assert run('--leela-jsonl=full.jsonl').ret == 1
        full = rows('full.jsonl')
        shards = []
        for i in range(2):
            out = f'shard{i}.jsonl'
            result = run('--leela-plan=plan.json', f'--leela-shard={i}/2', f'--leela-jsonl={out}')
            subset = rows(out)
            assert subset and result.ret == int(any(m['verdict'] != 'killed' for m in subset))
            assert all(m['mutant_id'] % 2 == i for m in subset)
            shards.extend(subset)
        assert sorted(shards, key=lambda m: m['mutant_id']) == full
        assert {m['verdict'] for m in full} == {'killed', 'survived'}
        assert max(Counter(tuple((k, v) for k, v in m.items() if k not in {'mutant_id', 'assertion_backed'}) for m in full).values()) > 1

        def verify(*outputs):
            return subprocess.run([sys.executable, '-m', 'pytest_leela.shard', 'plan.json', *outputs],
                                  cwd=pytester.path, capture_output=True, text=True, timeout=5)

        output0, output1 = ('shard0.jsonl', 'shard1.jsonl')
        good = verify(output0, output1)
        assert good.returncode == 1 and json.loads(good.stdout) == dict(Counter(m['verdict'] for m in full) | {'error': 0, 'timeout': 0})
        assert verify(output0).returncode == 2
        assert verify(output0, output0).returncode == 2
        sidecar = pytester.path / (output1 + '.receipt.json')
        old_receipt = sidecar.read_bytes()
        sidecar.unlink()
        assert verify(output0, output1).returncode == 2
        wrong = json.loads(old_receipt)
        wrong['plan'] = 'different plan'
        sidecar.write_text(json.dumps(wrong))
        assert verify(output0, output1).returncode == 2
        sidecar.write_bytes(old_receipt)
        result_file = pytester.path / output1
        intact = result_file.read_bytes()
        result_file.write_bytes(intact[:-1])
        assert verify(output0, output1).returncode == 2
        changed = [json.loads(line) for line in intact.splitlines()]
        changed[0]['wall_time_seconds'] += 1
        result_file.write_text(''.join(json.dumps(row) + '\n' for row in changed))
        assert verify(output0, output1).returncode == 2
        result_file.write_bytes(intact)

        for drifted, replacement in ((config, '[tool.pytest-leela]\nfail_on_error=false\n'), (helper, 'OFFSET = 0\n# changed helper\n')):
            original = drifted.read_text()
            drifted.write_text(replacement)
            out = f'{drifted.stem}-drift.jsonl'
            drift = run('--leela-plan=plan.json', '--leela-shard=0/2', f'--leela-jsonl={out}')
            assert drift.ret == 1
            drift.stdout.fnmatch_lines(['*local full mutation plan does not match*'])
            assert not (pytester.path / (out + '.receipt.json')).exists()
            assert not rows(out)
            drifted.write_text(original)

        mismatch = run('--leela-plan=plan.json', '--leela-shard=0/3', '--leela-jsonl=mismatch.jsonl')
        assert mismatch.ret == 1
        mismatch.stdout.fnmatch_lines(['*local full mutation plan does not match*'])
        assert not rows('mismatch.jsonl')

        (pytester.path / 'test_unrelated.py').write_text('def describe_unrelated():\n    def it_passes():\n        assert False\n')
        for i in range(2):
            out = f'failed{i}.jsonl'
            result = run('--leela-plan=plan.json', f'--leela-shard={i}/2', f'--leela-jsonl={out}')
            assert result.ret == 1
            result.stdout.fnmatch_lines(['*FAILED*test_unrelated.py::describe_unrelated::it_passes*'])
            assert not (pytester.path / out).exists()


    def it_package_initializer_has_same_identity_and_verdict_in_planned_shards(pytester):
        # The Engine regression covers serial initializer imports (including nested
        # packages). Cover the missing CLI/planner/coverage edge with the same
        # relative-import fixture, not a mocked runner or a pkg.__init__ import.
        package = pytester.path / 'identity_pkg'
        package.mkdir()
        target = package / '__init__.py'
        source = (
            'from .sibling import VALUE\n\n'
            'def value():\n'
            '    return VALUE\n\n'
            'def other():\n'
            '    return VALUE\n'
        )
        target.write_text(source)
        (package / 'sibling.py').write_text('VALUE = 7\n')
        pytester.makepyfile(test_identity='''
            import sys
            import identity_pkg as subject

            def describe_identity():
                def it_value():
                    assert subject is sys.modules['identity_pkg']
                    assert subject.__package__ == 'identity_pkg'
                    assert subject.__spec__.submodule_search_locations is not None
                    assert subject.value() == 7
                    assert subject.other() == 7
        ''')
        pytester.makeini('[pytest]')
        (pytester.path / 'pyproject.toml').write_text(
            '[tool.pytest-leela]\noperators=["return"]\nfail_on_error=true\n'
        )
        args = (
            '--leela', '--target', 'identity_pkg/__init__.py', '-q',
            '--basetemp', str(pytester.path.with_name(pytester.path.name + '-runtime')),
        )

        def run(*flags):
            result = pytester.run(sys.executable, '-m', 'pytest', *args, *flags, timeout=12)
            assert result.ret == 0
            result.assert_outcomes(passed=1)
            assert target.read_text() == source

        def rows(name):
            records = [json.loads(line) for line in (pytester.path / name).read_text().splitlines()]
            for row in records:
                assert row['schema_version'] == 2  # All new JSONL uses v2.
                assert row['wall_time_seconds'] >= 0
                row.pop('wall_time_seconds')
            return records

        run('--leela-write-plan=plan.json', '--leela-shard-count=2')
        run('--leela-jsonl=serial.jsonl')
        serial = rows('serial.jsonl')
        # Pin every identity field, not just a count or aggregate score. In
        # particular, __init__.py executes as identity_pkg, never identity_pkg.__init__.
        assert serial == [
            dict(schema_version=2, mutant_id=i, file_path=str(target),
                 module_name='identity_pkg', lineno=line, col_offset=4,
                 original_op='expr', replacement_op='None', verdict='killed', assertion_backed=True)
            for i, line in enumerate((4, 7))
        ]
        shards = []
        for i in range(2):
            output = f'initializer-shard{i}.jsonl'
            run('--leela-plan=plan.json', f'--leela-shard={i}/2', f'--leela-jsonl={output}')
            assert rows(output) == [serial[i]]
            assert (pytester.path / (output + '.receipt.json')).is_file()
            shards.append(output)
        verified = subprocess.run(
            [sys.executable, '-m', 'pytest_leela.shard', 'plan.json', *shards],
            cwd=pytester.path, capture_output=True, text=True, timeout=5,
        )
        assert verified.returncode == 0, verified.stdout + verified.stderr
        assert json.loads(verified.stdout) == {'killed': 2, 'survived': 0, 'timeout': 0, 'error': 0}
