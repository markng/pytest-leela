"""Focused lifecycle tests; no target replay or broad suite."""
import json
import time

import pytest

from scripts.baseline_observer import Observer


def describe_baseline_observer():
    @pytest.mark.parametrize('interval,duration', [(0, 1), (-1, 1), (float('nan'), 1),
                                                  (1, float('inf')), (1, 0)])
    def it_rejects_nonfinite_or_nonpositive_bounds(tmp_path, interval, duration):
        path = tmp_path / 'stacks'
        with pytest.raises(ValueError, match='finite and positive'):
            Observer(path, interval, duration)
        assert not path.exists()

    def it_stops_at_its_deadline_and_emits_only_frame_metadata(tmp_path):
        path = tmp_path / 'stacks'
        observer = Observer(path, 0.01, 0.08)
        observer.start()
        observer.thread.join(timeout=2)
        assert not observer.thread.is_alive()
        before = path.read_bytes()
        time.sleep(0.03)
        assert path.read_bytes() == before
        observer.close()
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert rows[-2]['event'] == 'observer-deadline'
        assert rows[-1]['event'] == 'observer-stop'
        frames = [f for row in rows if row['event'] == 'main-thread-stack' for f in row['frames']]
        assert frames
        assert all(set(f) == {'file', 'line', 'function'} for f in frames)
