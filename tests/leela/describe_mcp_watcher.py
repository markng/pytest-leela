"""Real integration with #57; never vendors or starts a second watcher."""
import asyncio
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import importlib.util
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from examples.leela_synthetic.fixture import prepare


def _stop_watcher(watch):
    """Reap an exited producer without masking its startup failure."""
    try:
        os.killpg(watch.pid, signal.SIGINT)
    except ProcessLookupError:
        pass
    watch.wait(timeout=5)


def describe_watcher_cleanup():
    def it_preserves_the_original_failure_when_the_producer_already_exited():
        watch = subprocess.Popen([sys.executable, "-c", "raise SystemExit(4)"],
                                 start_new_session=True)
        assert watch.wait(timeout=5) == 4
        with pytest.raises(AssertionError, match="watcher startup failed"):
            try:
                assert watch.poll() is None, "watcher startup failed"
            finally:
                _stop_watcher(watch)
        assert watch.returncode == 4


def describe_existing_watcher_integration():
    @pytest.mark.skipif(
        not os.environ.get("LEELA_WATCHER_PYTHON")
        and importlib.util.find_spec("pytest_leela.watch") is None,
        reason="separate #57 companion not installed; set LEELA_WATCHER_PYTHON to test its environment",
    )
    def it_invalidates_real_early_mcp_and_cli_feedback_on_edit(tmp_path):
        python = os.environ.get('LEELA_WATCHER_PYTHON', sys.executable)
        ROOT = tmp_path / 'checkout'
        prepare(ROOT)
        (ROOT / 'src').mkdir()
        subprocess.run(['git', 'mv', 'subject.py', 'src/subject.py'], cwd=ROOT, check=True)
        p = ROOT / 'pyproject.toml'
        p.write_text(p.read_text()+'pythonpath = ["src"]\n')
        subprocess.run(['git', 'add', '.'], cwd=ROOT, check=True)
        subprocess.run(['git', '-c', 'user.name=Proof', '-c', 'user.email=proof@invalid', 'commit', '-qm', 'Source subdirectory'], cwd=ROOT, check=True)
        events = ROOT / '.git' / 'leela-watch'
        events.mkdir(mode=0o700)
        journal = events / 'status.jsonl'
        URI = 'leela://mutation/status'

        async def check():
            with journal.open('w') as out, (ROOT/'watch.log').open('w') as err:
                watch = subprocess.Popen([python, '-m', 'pytest', '--leela-watch', '--target', 'src', '-q'],
                                         cwd=ROOT, stdout=out, stderr=err, start_new_session=True)
                try:
                    params = StdioServerParameters(command=python, args=[
                        '-m', 'pytest_leela.mcp', '--checkout', str(ROOT), '--status', str(journal),
                        '--events-dir', str(events), '--soft-time-threshold', '.1'], cwd=str(ROOT))
                    async with stdio_client(params) as (r,w):
                        async with ClientSession(r,w) as client:
                            await client.initialize()
                            async def snapshot():
                                return json.loads((await client.read_resource(URI)).contents[0].text)
                            async with asyncio.timeout(25):
                                while True:
                                    early = await snapshot()
                                    if len(early['events']) == 2 and (ROOT/'blocked').exists():
                                        break
                                    assert watch.poll() is None, (ROOT/'watch.log').read_text()
                                    await asyncio.sleep(.02)
                            assert [e['signal'] for e in early['events']] == ['survived', 'slow_kill'], early
                            assert not (ROOT/'release').exists()
                            args = params.args.copy()+['--once']
                            cli = subprocess.check_output([python, *args], cwd=ROOT, text=True)
                            assert json.loads(cli) == early
                            (ROOT/'describe_subject.py').write_text((ROOT/'describe_subject.py').read_text()+'\n# edit invalidates old generation\n')
                            async with asyncio.timeout(5):
                                while True:
                                    stale = await snapshot()
                                    if stale['state'] == 'superseded':
                                        break
                                    await asyncio.sleep(.01)
                            assert stale['events'] == []
                            assert not (events / (early['identity']['run']+'.jsonl')).exists()
                            assert early['identity']['checkout'] == str(ROOT)
                            assert (ROOT/'slow-behavior-failed').exists()
                finally:
                    _stop_watcher(watch)
            print('Real regular pytest --leela-watch + installed stdio/CLI proof passed')

        asyncio.run(check())
