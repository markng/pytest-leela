"""Keep the first-use documentation executable and locally navigable."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def test_documentation_links():
    pages = [ROOT / 'README.md', ROOT / 'PYPI_README.md', *sorted((ROOT / 'docs').glob('*.md'))]
    for page in pages:
        for target in re.findall(r'\]\(([^)]+)\)', page.read_text()):
            url = urlsplit(target)
            if url.scheme:
                assert url.scheme == 'https', (page, target)
                continue
            assert page.name != 'PYPI_README.md', target
            destination = page.parent / url.path if url.path else page
            assert destination.exists(), (page, target)
            if url.fragment:
                headings = re.findall(r'^#{1,6} (.+)$', destination.read_text(), re.M)
                anchors = [re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-') for h in headings]
                assert url.fragment in anchors, (page, target)


def test_pypi_readme_configuration():
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    assert config['project']['readme'] == {
        'file': 'PYPI_README.md', 'content-type': 'text/markdown',
    }


def test_readme_quick_start(tmp_path):
    readme = (ROOT / 'README.md').read_text()
    quick_start = readme.split('## Quick start\n', 1)[1].split('## Read the results', 1)[0]
    examples = re.findall(r'```python\n(.*?)```', quick_start, re.S)
    assert len(examples) == 2
    for name, content in zip(['calculator.py', 'test_calculator.py'], examples):
        (tmp_path / name).write_text(content)
    commands = re.findall(r'```bash\n(.*?)```', quick_start, re.S)
    assert len(commands) == 1
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
    for line in commands[0].strip().splitlines():
        assert line.startswith('python -m pytest')
        result = subprocess.run(
            [sys.executable, *line.split()[1:]], cwd=tmp_path, env=env,
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        if '--leela' in line:
            assert '100.0%' in result.stdout, result.stdout
