"""Bounded experiment contracts; no full suite or hosted dispatch."""
from pathlib import Path
from types import SimpleNamespace
import json

import pytest
from scripts import same_selector_timing as timing


def describe_same_selector_timing():
    def it_refuses_a_dirty_or_wrong_source_before_creating_output(tmp_path):
        output = tmp_path / 'evidence'
        with pytest.raises(ValueError, match='untouched'):
            timing.run(Path(__file__).resolve().parents[1], tmp_path, output, False)
        assert not output.exists()

    @pytest.mark.parametrize('drift', [False, True])
    def it_runs_only_two_bounded_cells_and_rejects_missing_or_drifting_attempts(tmp_path, monkeypatch, drift):
        root, inputs, output = tmp_path / 'source', tmp_path / 'inputs', tmp_path / 'output'
        monkeypatch.setattr(timing.fresh, 'clean_source', lambda p: None)
        monkeypatch.setattr(timing.evidence, 'digest', lambda p: timing.evidence.ARTIFACTS[p.name])
        monkeypatch.setattr(timing.evidence, 'unpack', lambda *args: None)
        monkeypatch.setattr(timing.evidence, 'verify_gate', lambda p: (SimpleNamespace(seal='sealed'), [], []))
        calls = []

        def bounded(args, cwd, env, log, timeout):
            route = args[-1]
            calls.append((route, cwd, timeout))
            ids = ['test.py::it_a']
            (output / f'{route}.result.json').write_text(json.dumps({'selected_test_ids': ids}))
            record = dict(selected_test_ids=ids, collected_test_ids=[] if drift else ids,
                          deadline_seconds=5, deadline_input={'selected_sum_seconds': .1})
            (output / f'{route}.stacks.log').write_text(json.dumps(dict(event='runner-attempt', record=record)) + '\n')
            return dict(returncode=0, outer_timed_out=False)

        monkeypatch.setattr(timing.replay, 'bounded', bounded)
        if drift:
            with pytest.raises(ValueError, match='incomplete timing cells'):
                timing.run(root, inputs, output, False)
        else:
            timing.run(root, inputs, output, False)
        assert calls == [('sealed', root, 950), ('live', root, 950)]
        report = json.loads((output / 'timing.json').read_text())
        assert report['ordered_selectors_equal']
        assert report['attempts_valid'] is (not drift)
        assert not report['full_shard_completion']
        assert not report['historical_parity_established']
