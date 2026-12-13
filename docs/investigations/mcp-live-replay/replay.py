"""Bounded SDK capture. Run from root with PYTHONPATH=. and mcp==1.30.0.
Generated pytest tests follow AGENTS.md: describe_* / it_*.
"""
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import mcp.types as types
from examples.leela_synthetic.fixture import prepare

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
URI = 'leela://synthetic/live'


async def main():
    start = time.monotonic()
    transcript = (OUT / '03-transcript.jsonl').open('w')
    notices = []

    def record(kind, payload):
        transcript.write(json.dumps(dict(elapsed=time.monotonic() - start,
                                         kind=kind, payload=payload)) + '\n')
        transcript.flush()

    async def handler(message):
        if isinstance(message, types.ServerNotification):
            record('notification', message.model_dump(mode='json', by_alias=True))
            if isinstance(message.root, types.ResourceUpdatedNotification):
                notices.append(str(message.root.params.uri))

    with tempfile.TemporaryDirectory(prefix='leela-1b071f43-') as temp:
        checkout = Path(temp) / 'fixture'
        prepare(checkout)
        params = StdioServerParameters(command=sys.executable,
            args=['-m', 'examples.leela_synthetic.probe', 'serve', str(checkout)],
            cwd=str(ROOT))
        try:
            async with asyncio.timeout(45):
                async with stdio_client(params) as (reader, writer):
                    async with ClientSession(reader, writer, message_handler=handler) as client:
                        initialized = await client.initialize()
                        record('initialize.response', initialized.model_dump(mode='json', by_alias=True))
                        assert initialized.capabilities.resources.subscribe
                        listed = await client.list_resources()
                        record('resources/list.response', listed.model_dump(mode='json', by_alias=True))

                        async def snapshot(label=None):
                            result = await client.read_resource(URI)
                            value = json.loads(result.contents[0].text)
                            if label:
                                record(label, value)
                                (OUT / (label + '.json')).write_text(json.dumps(value, indent=2) + '\n')
                            return value

                        initial = await snapshot('idle')
                        assert initial['state'] == 'idle' and initial['events'] == []
                        await asyncio.sleep(.1)
                        assert not notices and not (checkout / 'events.jsonl').exists()
                        record('resources/subscribe.request', {'uri': URI})
                        response = await client.subscribe_resource(URI)
                        record('resources/subscribe.response', response.model_dump(mode='json', by_alias=True))
                        while True:
                            early = await snapshot()
                            if len(early['events']) == 2 and (checkout / 'blocked').exists():
                                break
                            await asyncio.sleep(.02)
                        await snapshot('before-release')
                        assert early['state'] == 'running' and early['exit_code'] is None
                        assert [e['signal'] for e in early['events']] == ['survived', 'slow_kill']
                        assert [e['verdict'] for e in early['events']] == ['survived', 'killed']
                        assert early['events'][1]['wall_time_seconds'] >= .3
                        assert (checkout / 'slow-behavior-failed').exists()
                        assert not (checkout / 'release').exists()
                        await asyncio.sleep(.1)
                        assert len(notices) >= 2 and set(notices) == {URI}
                        count = len(notices)
                        await client.unsubscribe_resource(URI)
                        await client.subscribe_resource(URI)
                        await asyncio.sleep(.1)
                        assert len(notices) == count
                        assert await snapshot('resubscribed') == early
                        record('barrier.release', {'assertion_marker': True, 'notifications': count})
                        (checkout / 'release').touch()
                        while (await snapshot())['state'] != 'process-exited':
                            await asyncio.sleep(.02)
                        final = await snapshot('final')
                        assert final['exit_code'] == 1 and final['completed'] == 3
                        assert final['counts'] == dict(killed=2, survived=1, timeout=0, error=0)
                        assert not final['completion_verified']
                        record('verification', {'passed': True, 'notification_count': len(notices)})
        finally:
            (checkout / 'release').touch()
            dest = OUT / 'fixture-evidence'
            dest.mkdir(exist_ok=True)
            for path in checkout.iterdir():
                if path.is_file():
                    shutil.copyfile(path, dest / path.name)
            transcript.close()


if __name__ == '__main__':
    asyncio.run(main())
