"""Check built metadata locally; never upload artifacts.

Usage: python scripts/check_distribution.py dist/*
"""

from email.parser import BytesParser
from pathlib import Path
import sys
import tarfile
import zipfile

expected = Path('PYPI_README.md').read_text()
assert sys.argv[1:], 'Pass wheel and sdist paths'
for argument in sys.argv[1:]:
    path = Path(argument)
    if path.suffix == '.whl':
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.endswith('.dist-info/METADATA')]
            assert len(names) == 1, names
            raw = archive.read(names[0])
    else:
        with tarfile.open(path) as archive:
            members = archive.getnames()
            root = members[0].split('/')[0]
            for name in ['README.md', 'PYPI_README.md', 'pyproject.toml']:
                assert f'{root}/{name}' in members, name
            for doc in Path('docs').glob('*.md'):
                assert f'{root}/{doc}' in members, doc
            stream = archive.extractfile(f'{root}/PKG-INFO')
            assert stream is not None
            raw = stream.read()
    metadata = BytesParser().parsebytes(raw)
    assert metadata['Name'] == 'pytest-leela'
    assert metadata['Description-Content-Type'] == 'text/markdown'
    assert metadata.get_payload().strip() == expected.strip()
    assert '## Quick start' not in metadata.get_payload()
    print(f'{path}: concise Markdown description matches PYPI_README.md')
