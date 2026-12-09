"""Branch-only plan preimage diagnostics. Never authorizes or relaxes resolution."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import platform

from pytest_leela import __version__, engine, shard
from pytest_leela.config import load_config

FIELDS = ('count', 'implementation', 'python', 'system', 'machine', 'pytest',
          'leela', 'distributions', 'config', 'targets', 'modules', 'test_ids',
          'project_files', 'selectors', 'occurrence_node_types')


def reconstruct(root, snapshot, receipt):
    """Recover the SEALED preimage, or refuse to label it a shared contract.

    Source identities come from the clean pinned checkout. Runtime comes from
    the planner receipt. The final digest must equal the sealed fingerprint.
    This is evidence reconstruction, NOT verification of the current lane
    against a substituted runtime or selector list.
    """
    root = Path(root).resolve()
    args = receipt['argv']
    files = sorted(set(args[i + 1] for i, arg in enumerate(args) if arg == '--target'))
    if not files:
        raise ValueError('contract reconstruction requires explicit targets')

    def identity(path):
        path = (root / path).resolve(strict=True)
        return [path.relative_to(root).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()]

    modules, node_types = [], {}
    for file in files:
        names = {row[2] for row in snapshot['occurrences'] if row[1] == file}
        if len(names) > 1:
            raise ValueError(f'ambiguous module for target: {file}')
        # Targets with zero runnable occurrences have no sealed module row.
        # Try the regular src-layout name; the complete digest must prove it.
        parts = Path(file).with_suffix('').parts
        module = names.pop() if names else '.'.join(parts[1:] if parts[0] == 'src' else parts)
        modules.append([module, file])
        for point in engine.find_mutation_points((root / file).read_text(), str(root / file), module):
            node_types[(file, module, point.lineno, point.col_offset, point.original_op)] = point.node_type
    sources = [identity(p) for p in root.rglob('*.py')
               if not set(p.relative_to(root).parts) & {'.git', '__pycache__', '.pytest_cache', '.mypy_cache'}]
    # The resolver fingerprints config.inipath too. Accept only a digest-proven choice.
    configs = [root / name for name in ('pytest.ini', '.pytest.ini', 'pyproject.toml', 'tox.ini', 'setup.cfg')
               if (root / name).is_file()]
    candidates = []
    for config in configs or [None]:
        project = sorted(sources + ([identity(config)] if config else []))
        contract = [snapshot['count'], 'cpython', receipt['python'], platform.system(), platform.machine(),
                    dict(receipt['versions'])['pytest'], __version__, receipt['versions'],
                    asdict(load_config(root)), [identity(f) for f in files], modules,
                    snapshot['test_ids'], project, snapshot['selectors'],
                    [[row, node_types[tuple(row[1:6])]] for row in snapshot['occurrences']]]
        if shard._digest(contract) == snapshot['fingerprint']:
            candidates.append(contract)
    if len(candidates) != 1:
        raise ValueError('cannot reconstruct the sealed shared contract from source and planner receipt')
    return json.loads(json.dumps(candidates[0]))


def differences(shared, local):
    """All unequal fields, with exact values; no selector sorting or filtering."""
    return {name: {'shared': old, 'local': new}
            for name, old, new in zip(FIELDS, shared, local, strict=True) if old != new}


@contextmanager
def capture():
    """Observe the real resolver's digest input without replacing its result."""
    original = shard._digest
    records = []

    def digest(value):
        if isinstance(value, list) and len(value) == len(FIELDS):
            records.append(json.loads(json.dumps(value)))
        return original(value)

    shard._digest = digest
    try:
        yield records
    finally:
        shard._digest = original
