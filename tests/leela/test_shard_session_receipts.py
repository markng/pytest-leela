"""Receipt handling at the session hook, before the shard engine is entered."""

# Import shard inside examples/helpers, not during collection: an import-time
# guard mutant must reach the call-phase contract, not abort the selected suite.

import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pytest_leela.config import LeelaConfig


def describe_session_receipt_guard():
    @pytest.mark.parametrize('trace', [True, False], ids=['trace-without-events', 'existing-receipt'])
    def it_session_receipt_guard(tmp_path, monkeypatch, capsys, trace):
        from pytest_leela.shard import SelectionTraceWritten, Shard, receipt_path

        plugin_module = importlib.import_module('pytest_leela.plugin')
        events = tmp_path / 'events.jsonl'
        receipt = receipt_path(events)
        if not trace:
            receipt.write_bytes(b'existing completion receipt\n')
        options = {'leela_jsonl': None if trace else str(events)}
        config = Mock(rootpath=tmp_path)
        config.stash = pytest.Stash()
        config.getoption.side_effect = lambda name, default=None: options.get(name, default)
        config.pluginmanager.hasplugin.return_value = False
        session = SimpleNamespace(config=config, items=[], exitstatus=0)
        plugin = plugin_module.LeelaPlugin(config)
        shard = Shard(
            tmp_path / 'plan.json', tmp_path,
            trace_path=tmp_path / 'trace.json' if trace else None,
            trace_mutant=0 if trace else None,
        )
        plugin._shard = shard
        monkeypatch.setattr(plugin_module, 'load_config', lambda _: LeelaConfig())
        monkeypatch.setattr(plugin, '_resolve_target_files', lambda _: [str(tmp_path / 'calc.py')])
        # Stop at the engine boundary: this test is about the session's receipt
        # preflight, not plan validation or mutant dispatch inside the engine.
        run = Mock(side_effect=SelectionTraceWritten)
        monkeypatch.setattr(plugin_module.Engine, 'run', run)

        plugin.pytest_sessionfinish(session, exitstatus=0)

        output = capsys.readouterr().out
        if trace:
            assert session.exitstatus == 0
            run.assert_called_once()
            assert run.call_args.kwargs['shard'] is shard
            assert 'verified selection trace written; no mutants executed' in output
            assert not list(tmp_path.glob('*.receipt.json'))
        else:
            assert session.exitstatus == 1
            run.assert_not_called()
            assert 'shard completion receipt already exists' in output
            assert receipt.read_bytes() == b'existing completion receipt\n'
        assert not events.exists()
