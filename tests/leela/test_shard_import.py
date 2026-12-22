"""The shard verifier must not run its CLI when imported as a library."""

import importlib
import sys

import pytest
import pytest_leela


def describe_shard_import_contract():
    def it_does_not_parse_cli_arguments(monkeypatch):
        # Exercise the import contract during the call, where SystemExit becomes
        # an assertion failure rather than aborting collection.
        monkeypatch.delitem(sys.modules, 'pytest_leela.shard', raising=False)
        monkeypatch.delattr(pytest_leela, 'shard', raising=False)
        monkeypatch.setattr(sys, 'argv', ['pytest_leela.shard'])
        try:
            module = importlib.import_module('pytest_leela.shard')
        except SystemExit as exc:
            pytest.fail(f'shard CLI ran on import (exit {exc.code})')
        assert callable(module.main)
