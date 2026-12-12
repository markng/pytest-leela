"""Opt-in stdio experiment, not the #57 watcher or a production architecture."""
import argparse
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import uuid

from examples.leela_synthetic.fixture import FILES, prepare
from examples.leela_synthetic.projection import JsonlTail, Projection, RunIdentity

URI = "leela://synthetic/live"


async def serve(checkout: Path, threshold: float) -> None:
    from mcp.server.lowlevel import Server
    from mcp.server.lowlevel.helper_types import ReadResourceContents
    from mcp.server.stdio import stdio_server
    import mcp.types as types

    checkout = checkout.resolve(strict=True)
    if {p.name for p in checkout.iterdir()} != {*FILES, ".git"}:
        raise ValueError("only the freshly prepared fixture is allowed")
    for name, text in FILES.items():
        path = checkout / name
        if path.is_symlink() or path.read_text(encoding="utf-8") != text:
            raise ValueError("only an unchanged prepared synthetic checkout is allowed")
    for name in ("events.jsonl", "blocked", "release", "producer.log", "slow-behavior-failed"):
        if (checkout / name).exists() or (checkout / name).is_symlink():
            raise ValueError("a fresh checkout is required")
    revision = subprocess.check_output(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "-C", str(checkout), "diff", "--exit-code",
                    "HEAD", "--", *FILES], check=True, stdout=sys.stderr)
    identity = RunIdentity(str(checkout), revision, str(uuid.uuid4()))
    projection = Projection(identity, threshold)
    server = Server("leela-synthetic-probe")
    subscribed = False
    task = None
    process = None

    async def produce(session):
        nonlocal process
        events = checkout / "events.jsonl"
        with (checkout / "producer.log").open("xb") as log:
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pytest", "-p", "leela", "-q",
                "--target", "subject.py",
                "--leela-jsonl", str(events), cwd=checkout,
                stdout=log, stderr=log,
                env={"PATH": os.defpath, "LANG": "C.UTF-8",
                     "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                     "PYTEST_PLUGINS": "pytest_describe.plugin"},
            )
            projection.start()
            if subscribed:
                await session.send_resource_updated(types.AnyUrl(URI))
            tail = JsonlTail()
            while True:
                # Observe exit before the final drain, not after: no lost last row.
                exited = process.returncode is not None
                if tail.read(events, projection) and subscribed:
                    await session.send_resource_updated(types.AnyUrl(URI))
                if exited:
                    break
                await asyncio.sleep(0.01)
            projection.finish(process.returncode, truncated=bool(tail.pending))
            if subscribed:
                await session.send_resource_updated(types.AnyUrl(URI))

    def require_uri(uri):
        if str(uri) != URI:
            raise ValueError("unknown resource")

    @server.list_resources()
    async def list_resources():
        return [types.Resource(uri=types.AnyUrl(URI), name="Synthetic live results",
                               mimeType="application/json")]

    @server.read_resource()
    async def read_resource(uri):
        require_uri(uri)
        if task is not None and task.done() and not task.cancelled():
            if task.exception() is not None:
                # Decoder exceptions may contain private source or paths.
                raise ValueError("synthetic producer failed; inspect local producer.log")
        return [ReadResourceContents(content=projection.snapshot(),
                                     mime_type="application/json")]

    @server.subscribe_resource()
    async def subscribe(uri):
        nonlocal subscribed, task
        require_uri(uri)
        subscribed = True
        if task is None:
            task = asyncio.create_task(produce(server.request_context.session))
        # No replay notification. Read gives the current generation's snapshot.

    @server.unsubscribe_resource()
    async def unsubscribe(uri):
        nonlocal subscribed
        require_uri(uri)
        subscribed = False

    try:
        async with stdio_server() as (reader, writer):
            options = server.create_initialization_options()
            options.capabilities.resources.subscribe = True
            await server.run(reader, writer, options)
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if process is not None and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except TimeoutError:
                process.kill()
                await process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "serve"])
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--soft-time-threshold", type=float, default=0.1)
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args.checkout)
    else:
        asyncio.run(serve(args.checkout, args.soft_time_threshold))


if __name__ == "__main__":
    main()
